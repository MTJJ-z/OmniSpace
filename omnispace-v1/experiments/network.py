"""Small typed temporal encoders with a matched training budget and frozen task boundary."""

from __future__ import annotations

from time import perf_counter

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from omni.graph import BLOCKS, CONTEXT, VARIANTS, WIDTH, topology
from omni.series import (
    ACTION,
    EDGE_NAMES,
    FIELDS,
    FUTURE,
    HIDDEN_INDEX,
    HISTORY,
    INTENT,
    NAMES,
    REGRESSION,
    RELATIONS,
    REVISION,
    STEPS,
    TASKS,
)

from .metrics import STATE_COUNT
from .train import record, timings
from .views import masked

INPUT = STEPS * len(FIELDS) + 2


class Encoder(nn.Module):
    def __init__(self, name):
        super().__init__()
        self.name = name
        if name == "dense":
            self.flat = nn.Sequential(
                nn.Linear(INPUT * len(NAMES), 32),
                nn.SiLU(),
                nn.Dropout(0.14),
                nn.Linear(32, CONTEXT),
                nn.SiLU(),
            )
            return
        kind, v = name.split("_")
        membership, pool, edges = topology(kind)
        src, dst, edge, rel, weight = zip(*edges, strict=True)
        for k, a in (
            ("pool", pool),
            ("membership", membership),
            ("src", src),
            ("dst", dst),
            ("edge", edge),
            ("rel", rel),
            ("weight", weight),
        ):
            self.register_buffer(k, torch.tensor(a), persistent=False)
        self.temporal = nn.Linear(INPUT, WIDTH)
        self.channel = nn.Parameter(0.02 * torch.randn(len(NAMES), WIDTH))
        self.blocks = nn.ModuleList([nn.Linear(WIDTH, WIDTH) for _ in range(BLOCKS)])
        # Keep the same initialization for every shared parameter, also in
        # the no-edge control. Unused edge parameters are discarded.
        messages = nn.ModuleList([nn.Linear(WIDTH, WIDTH, bias=False) for _ in range(BLOCKS)])
        self.messages = messages if v != "local" else None
        self.readout = nn.Sequential(
            nn.Linear(2 * len(NAMES) * WIDTH, CONTEXT), nn.SiLU(), nn.Dropout(0.15)
        )
        self.beta = nn.Parameter(torch.zeros(len(EDGE_NAMES))) if v in ("weight", "gate") else None
        if v == "gate":
            with torch.random.fork_rng(devices=[]):
                self.emit = nn.Linear(WIDTH, 1, bias=False)
                self.receive = nn.Linear(WIDTH, 1, bias=False)
            self.fresh = nn.Parameter(torch.zeros(2))
        else:
            self.emit = None

    def forward(self, x, drop=(), *, monitor=None):
        batch = x.shape[0]
        history = x[:, :HISTORY]
        total = history[:, :, :, 0].sum(1)
        count = history[:, :, :, 1].sum(1)
        mean = total / count.clamp_min(1)
        stats = torch.stack([mean, count / HISTORY], dim=2)
        features = torch.cat([x.transpose(1, 2).flatten(2), stats], dim=2)
        if self.name == "dense":
            return self.flat(features.flatten(1))
        local = F.silu(self.temporal(features) + self.channel)
        h = self.pool @ local
        if self.messages is not None:
            # Edge interventions keep all other edge coefficients fixed.
            w = self.weight
            if drop:
                keep = x.new_ones(len(RELATIONS))
                keep[list(drop)] = 0
                w = w * keep[self.edge]
            if self.beta is not None:
                w = w * torch.exp(2 * torch.tanh(self.beta[self.rel]))
            if self.emit is not None:
                current = x[:, -1, :]
                reliability = (current[:, :, 1] * (1 - current[:, :, 2])).unsqueeze(2)
                fresh = (self.pool @ reliability).squeeze(2)
        for i, layer in enumerate(self.blocks):
            z = layer(h)
            if self.messages is not None:
                strength = w.expand(batch, -1)
                if self.emit is not None:
                    src = self.emit(h).squeeze(2) + self.fresh[0] * fresh
                    dst = self.receive(h).squeeze(2) + self.fresh[1] * fresh
                    strength = 2 * strength * torch.sigmoid(src[:, self.src] + dst[:, self.dst])
                if monitor is not None:
                    monitor.append(strength.detach() / self.weight)
                n = h.shape[1]
                a = x.new_zeros((batch, n, n))
                a[:, self.dst, self.src] = strength
                z = z + self.messages[i](torch.bmm(a, h))
            h = h + F.silu(z)
        return self.readout(torch.cat([local.flatten(1), h[:, self.membership, :].flatten(1)], dim=1))


class Forecast(nn.Module):
    def __init__(self, name):
        super().__init__()
        if name not in VARIANTS:
            raise ValueError(name)
        self.name = name
        self.encoder = Encoder(name)
        self.typical = nn.Linear(CONTEXT, 1)
        self.future = nn.Sequential(
            nn.Linear(CONTEXT + len(ACTION), 32), nn.SiLU(), nn.Linear(32, len(FUTURE))
        )
        self.intent = nn.Sequential(
            nn.Linear(CONTEXT, 16), nn.SiLU(), nn.Dropout(0.18), nn.Linear(16, len(INTENT))
        )

    def forward(self, x, action, drop=(), *, monitor=None):
        # Mask the entire history before *any* mixing. No chosen action is
        # available to the typical or intent path. No gradients flow back from
        # the preference/impact heads into the state encoder.
        masked_x = x.clone()
        masked_x[:, :, HIDDEN_INDEX] = 0
        t = self.typical(self.encoder(masked_x, drop))
        h = self.encoder(x, drop, monitor=monitor)
        a = F.one_hot(action, len(ACTION)).float()
        f = self.future(torch.cat([h, a], dim=1))
        return torch.cat([t, f, self.intent(h.detach())], dim=1)

    def export(self):
        return {
            "feature_version": REVISION,
            "tasks": list(TASKS),
            "format": "graph-v1",
            "variant": self.name,
            "parameters": {k: p.detach().cpu().tolist() for k, p in self.state_dict().items()},
        }

    @classmethod
    def restore(cls, artifact):
        if (
            artifact.get("format") != "graph-v1"
            or artifact["feature_version"] != REVISION
            or tuple(artifact["tasks"]) != TASKS
        ):
            raise ValueError("不匹配的图参数")
        net = cls(artifact["variant"])
        net.load_state_dict(
            {k: torch.tensor(v, dtype=torch.float32) for k, v in artifact["parameters"].items()},
            strict=True,
        )
        return net.eval()

    @torch.inference_mode()
    def predict(self, x, action, *, drop=(), edge_drop=(), monitor=None):
        self.eval()
        inputs = torch.as_tensor(masked(x, drop=drop), dtype=torch.float32)
        actions = torch.as_tensor(action, dtype=torch.long)
        output = []
        for start in range(0, len(x), 384):
            piece = slice(start, start + 384)
            output.append(
                self(inputs[piece], actions[piece], edge_drop, monitor=monitor).sigmoid().numpy()
            )
        return np.vstack(output).astype(np.float64)


def objective(logits, labels):
    observed = torch.isfinite(labels)
    y = torch.nan_to_num(labels)
    binary = F.binary_cross_entropy_with_logits(logits, y, reduction="none")
    duration = (torch.sigmoid(logits) - y).abs()
    regress = logits.new_tensor([n in REGRESSION for n in TASKS], dtype=torch.bool)
    loss = torch.where(regress, 2 * duration, binary)
    valid = observed.sum(dim=0).clamp_min(1)
    task = (loss * observed).sum(dim=0) / valid
    return task[:STATE_COUNT].mean(), task[STATE_COUNT:].mean()


def fit_network(root, folder, name, seed, train, cal, val, epochs=12, batch=192):
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    shuffle = torch.Generator().manual_seed(10 * seed + 1)
    network = Forecast(name)
    state_parameters = [p for k, p in network.named_parameters() if not k.startswith("intent.")]
    optim = torch.optim.AdamW(state_parameters, lr=0.004, weight_decay=0.025)
    intent = torch.optim.AdamW(network.intent.parameters(), lr=0.0025, weight_decay=0.05)
    schedule = [
        torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs, eta_min=0.0005)
        for opt in (optim, intent)
    ]
    x, y, a = (torch.as_tensor(train[k]) for k in ("x", "y", "action"))
    a = a.long()
    trace = []
    start = perf_counter()
    for _ in range(epochs):
        network.train()
        history = []
        for idx in torch.randperm(len(y), generator=shuffle).split(batch):
            network.zero_grad(set_to_none=True)
            z = network(x[idx], a[idx])
            ls, li = objective(z, y[idx])
            (ls + li).backward()
            nn.utils.clip_grad_norm_(state_parameters, 1.0)
            nn.utils.clip_grad_norm_(network.intent.parameters(), 1.0)
            optim.step()
            intent.step()
            history.append([ls.item(), li.item()])
        for scheduler in schedule:
            scheduler.step()
        trace.append(np.mean(history, axis=0).tolist())
    seconds = perf_counter() - start
    raw = {k: network.predict(d["x"], d["action"]) for k, d in val.items()}
    calibration = network.predict(cal["x"], cal["action"]), cal["y"]
    artifact = network.export()
    loaded = Forecast.restore(artifact)
    hold = val["val_time"]
    error = float(np.max(abs(loaded.predict(hold["x"], hold["action"]) - raw["val_time"])))
    if error > 1e-6:
        raise ValueError("加载后输出不一致")
    cost = dict(
        fit_s=seconds,
        parameters=sum(p.numel() for p in network.parameters()),
        inference=timings(lambda: network.predict(hold["x"][:1], hold["action"][:1]), n=31),
    )
    return record(
        root,
        folder,
        name,
        seed,
        artifact,
        calibration,
        raw,
        val,
        cost,
        config={
            "epochs": epochs,
            "batch": batch,
            "threads": 1,
            "torch": torch.__version__,
            "device": "cpu",
            "steps": epochs * len(range(0, len(y), batch)),
        },
        export_max_error=error,
        trace=trace,
    )
