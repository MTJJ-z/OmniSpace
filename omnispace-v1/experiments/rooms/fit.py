"""Fit and export scores. No household identifiers, test data or control calls here."""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

import numpy as np
import torch
from torch.nn import functional as F

from omni import room_channels as c
from omni import room_graph as g

from ..rare.models import binary, predict_head, rescale
from ..views import calibrate
from . import net
from .inputs import mask

BASE = ("mean", "persist", "linear", "trees")
CANDIDATES = BASE + g.NEURAL
RATE = 0.0038
TREES = 54


@dataclass(frozen=True)
class Features:
    x: np.ndarray
    layout: np.ndarray

    @classmethod
    def pack(cls, view):
        return cls(view.encode(), view.layout.astype("int64"))

    def __len__(self):
        return len(self.x)

    def flat(self, typical):
        ordered = mask(self.x, typical).reshape(len(self), -1)
        bits = (self.layout[:, None] >> np.arange(4)) & 1
        return np.hstack([ordered, bits]).astype("float64")

    def take(self, idx):
        return Features(self.x[idx], self.layout[idx])

    def check(self):
        if self.x.shape != (len(self), c.COUNT, c.INPUT) or not np.isfinite(self.x).all():
            raise ValueError("观测格式错误")
        if (
            self.layout.shape != (len(self),)
            or not ((0 <= self.layout) & (self.layout < c.LAYOUTS)).all()
        ):
            raise ValueError("拓扑格式错误")


def setup():
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)


def neural(name, data, y, seed, design):
    setup()
    x, layout = torch.from_numpy(data.x), torch.from_numpy(data.layout)
    known = torch.from_numpy(np.isfinite(y))
    targets = torch.from_numpy(np.nan_to_num(y).astype("float32"))
    batches = np.random.default_rng([seed, 10]).integers(0, len(x), (design.steps, design.batch))
    net_model = net.build(name, seed)
    params = sum(a.numel() for a in net_model.parameters() if a.requires_grad)
    optim = torch.optim.AdamW(net_model.parameters(), lr=RATE, weight_decay=0.008)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(
        optim, T_max=design.steps, eta_min=RATE * 0.16
    )
    history = []
    net_model.train()
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed + 1)
        for step, keys in enumerate(batches, 1):
            b = torch.from_numpy(keys)
            optim.zero_grad(set_to_none=True)
            logits = net.forecast(net_model, x[b], layout[b])
            labels = F.binary_cross_entropy_with_logits(logits, targets[b], reduction="none")
            valid = known[b]
            loss = ((labels * valid).sum(dim=0) / valid.sum(dim=0).clamp_min(1)).mean()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net_model.parameters(), 2.0, error_if_nonfinite=True)
            optim.step()
            schedule.step()
            if step in (1, design.steps) or step % 100 == 0:
                history.append([step, float(loss.detach())])
    state = {k: v.detach().cpu().tolist() for k, v in net_model.state_dict().items()}
    return {"state": state}, dict(
        parameters=params, updates=design.steps, examples=int(batches.size), log=history
    )


def light(name, data, y, seed, cal):
    if name in ("mean", "persist"):
        rates = [float((np.nansum(a, dtype=float) + 1) / (np.isfinite(a).sum() + 2)) for a in y.T]
        return {"rate": rates}, dict(parameters=len(rates))
    heads = []
    size = 0
    worst = 0.0
    for idx, labels in enumerate(y.T):
        if idx in (0, 1):
            matrix = data.flat(idx == 0)
            probe = cal.take(slice(0, 256)).flat(idx == 0)
        head, train_call = binary(matrix, labels, seed, tree=name == "trees", steps=TREES, weight=1.0)
        # Compare exported thresholds and folded linear coefficients to the
        # estimator before dropping the training runtime.
        error = np.max(np.abs(train_call(probe) - predict_head(head, probe)))
        if error > 1e-6:
            raise AssertionError(("模型导出误差", error))
        worst = max(worst, error)
        heads.append(head)
        size += (
            sum(len(tree) for tree in head.get("trees", ()))
            if "trees" in head
            else 1 + len(head.get("linear", ()))
        )
    measure = "tree_nodes" if name == "trees" else "parameters"
    return {"heads": heads}, {measure: size, "serialization_max_abs": float(worst)}


def decode(model):
    if model["schema"] != c.SCHEMA or model["name"] not in CANDIDATES:
        raise ValueError("模型格式或版本错误")
    if model["name"] not in g.NEURAL:
        return None
    obj = net.build(model["name"], model["seed"])
    obj.load_state_dict({k: torch.tensor(v, dtype=torch.float32) for k, v in model["state"].items()})
    obj.eval()
    return obj


def predict_base(model, data):
    name = model["name"]
    if name in ("mean", "persist"):
        pred = np.broadcast_to(np.asarray(model["rate"]), (len(data), len(c.TASKS))).copy()
        if name == "persist":
            current = data.x[:, c.TARGET, -len(c.FIELDS) :]
            seen = current[:, 2] == 1
            pred[seen, 1:] = (current[seen, 0:1] + 1) / 2
        return pred
    now = data.flat(True)
    future = data.flat(False)
    return np.stack(
        [predict_head(head, now if i == 0 else future) for i, head in enumerate(model["heads"])], axis=1
    )


class Predictor:
    def __init__(self, model):
        self.model = model
        self.net = decode(model)

    def raw(self, data, cut=None):
        if self.net is None:
            if cut is not None:
                raise ValueError("轻量基线不支持图遮挡")
            return predict_base(self.model, data)
        x, layout = torch.from_numpy(data.x), torch.from_numpy(data.layout)
        with torch.inference_mode():
            batches = [
                torch.sigmoid(net.forecast(self.net, q, r, cut))
                for q, r in zip(x.split(192), layout.split(192), strict=True)
            ]
            return torch.cat(batches).numpy().astype(float)

    def __call__(self, data, cut=None):
        p = calibrate(self.raw(data, cut), self.model["scale"])
        if not np.isfinite(p).all():
            raise ValueError("预测出现非有限值")
        return p


def fit(name, seed, design, train, labels, cal, targets):
    if name not in CANDIDATES:
        raise ValueError(name)
    for data, y in ((train, labels), (cal, targets)):
        data.check()
        if y.shape != (len(data), len(c.TASKS)) or not np.isin(y[~np.isnan(y)], (0, 1)).all():
            raise ValueError("监督标签格式错误")
    start = perf_counter()
    if name in g.NEURAL:
        params, cost = neural(name, train, labels, seed, design)
    else:
        params, cost = light(name, train, labels, seed, cal)
    model = {"schema": c.SCHEMA, "name": name, "seed": seed, **params}
    cost["train_s"] = perf_counter() - start
    p = Predictor(model).raw(cal)
    scales = []
    for i in range(len(c.TASKS)):
        cfg = {"kind": "linear", "scale": [1.0, 0.0]}
        if name not in ("mean", "persist"):
            rescale(cfg, p[:, i], targets[:, i])
        scales.append(cfg["scale"])
    model["scale"] = scales
    cost["total_s"] = perf_counter() - start
    return model, cost
