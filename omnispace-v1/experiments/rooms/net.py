"""Small matched neural models. CPU only. Both views share all trainable units."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from omni import room_channels as c
from omni import room_graph as g


@dataclass(frozen=True)
class Tables:
    read: torch.Tensor
    composition: torch.Tensor
    prior: torch.Tensor
    kind: torch.Tensor
    allowed: torch.Tensor
    size: tuple[int, ...]
    edges: tuple[int, ...]


@lru_cache(maxsize=2 * (len(g.CUTS) + 1))
def tables(unit, cut=None):
    """Only structural data are cached, never household values or hidden vectors."""
    variants = [g.graph(k, unit, cut) for k in range(c.LAYOUTS)]
    sizes = tuple(len(v.members) for v in variants)
    n = max(sizes)
    shape = c.LAYOUTS, n
    read = np.zeros((*shape, c.COUNT), np.float32)
    kind = np.full((*shape, n), -1, "int64")
    for i, v in enumerate(variants):
        for j, members in enumerate(v.members):
            read[i, j, list(members)] = 1 / len(members)
        kind[i, : sizes[i], : sizes[i]] = v.links
    composition = read @ np.eye(len(c.TYPES), dtype=np.float32)[list(c.TYPE_IDS)]
    prior = np.log(np.array(g.PRIORS, dtype=np.float32))[np.maximum(0, kind)]
    return Tables(
        *(torch.from_numpy(a) for a in (read, composition, prior, np.maximum(0, kind), kind >= 0)),
        sizes,
        tuple(v.edges for v in variants),
    )


def coefficients(scores, allowed):
    # Some rows represent padding or a complete edge cut. They must contribute
    # zero, not a uniform mixture and not NaN.
    v = torch.softmax(scores.masked_fill(~allowed, -1.0e9), dim=-1)
    return v * allowed


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.own = nn.Linear(g.WIDTH, g.WIDTH)
        self.send = nn.Linear(g.WIDTH, g.WIDTH, bias=False)

    def forward(self, h, weights):
        msg = torch.bmm(weights, h)
        next_h = F.silu(self.own(h) + self.send(msg)) + h
        return next_h, msg


class GraphNet(nn.Module):
    def __init__(self, name):
        super().__init__()
        if name not in g.NEURAL or name == "dense":
            raise ValueError(name)
        self.unit, self.variant = name.split("_")
        w = g.WIDTH
        self.history = nn.Linear(c.INPUT, w)
        self.offset = nn.Parameter(torch.randn(len(c.TYPES), w) * 0.10)
        self.gain = nn.Parameter(torch.randn(len(c.TYPES), w) * 0.19 + 1)
        self.area = nn.Parameter(torch.randn(3, w) * 0.10)
        self.blocks = nn.ModuleList(Block() for _ in range(g.DEPTH))
        self.read = nn.Sequential(
            nn.Linear(3 * w, g.READOUT), nn.SiLU(), nn.Dropout(0.1), nn.Linear(g.READOUT, len(c.TASKS))
        )
        self.register_buffer("types", torch.tensor(c.TYPE_IDS), persistent=False)
        self.register_buffer("zones", torch.tensor(c.ZONES), persistent=False)
        if self.variant in ("weight", "gate"):
            self.beta = nn.Parameter(torch.zeros(len(c.TYPES), len(c.TYPES)))
            self.prior_shift = nn.Parameter(torch.zeros(len(g.RELATIONS)))
        if self.variant == "gate":
            with torch.random.fork_rng(devices=[]):
                self.query = nn.ModuleList(nn.Linear(w, g.KEY, bias=False) for _ in range(g.DEPTH))
                self.key = nn.ModuleList(nn.Linear(w, g.KEY, bias=False) for _ in range(g.DEPTH))
        if self.variant == "local":
            for layer in self.blocks:
                layer.send.requires_grad_(False)

    def fixed(self, t):
        z = t.prior
        if self.variant in ("weight", "gate"):
            features = t.composition
            adjustment = features @ self.beta @ features.transpose(-1, -2)
            z = z + self.prior_shift[t.kind] + adjustment
        return z

    def forward(self, x, layout, cut=None, *, trace=None):
        tab = tables(self.unit, "all" if self.variant == "local" else cut)
        base = self.fixed(tab)
        encoded = F.silu(
            self.history(x) * self.gain[self.types] + self.offset[self.types] + self.area[self.zones]
        )
        h = torch.bmm(tab.read[layout], encoded)
        if self.variant == "gate":
            prior = base[layout]
            allowed = tab.allowed[layout]
        else:
            fixed = coefficients(base, tab.allowed)[layout]
        for k, layer in enumerate(self.blocks):
            if self.variant == "gate":
                a, b = self.query[k](h), self.key[k](h)
                gate = torch.bmm(a, b.transpose(-1, -2)) / math.sqrt(g.KEY)
                w = coefficients(prior + 2 * torch.tanh(gate), allowed)
            else:
                w = fixed
            h, msg = layer(h, w)
            if trace is not None:
                trace.append(w.detach().cpu().numpy().copy())
        return self.read(torch.cat([encoded[:, c.TARGET], h[:, 0], msg[:, 0]], dim=-1))


class Dense(nn.Module):
    """Fixed semantic ordering, no graph prior. Include the same four layout bits."""

    def __init__(self):
        super().__init__()
        self.layers = nn.Sequential(
            nn.Linear(c.INPUT * c.COUNT + 4, 8), nn.SiLU(), nn.Dropout(0.1), nn.Linear(8, len(c.TASKS))
        )

    def forward(self, x, layout, cut=None):
        if cut is not None:
            raise ValueError("没有图连接")
        bits = (layout[:, None] >> torch.arange(4)) & 1
        return self.layers(torch.cat((x.flatten(1), bits.to(dtype=x.dtype)), 1))


def build(name, seed):
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(int(seed))
        return Dense() if name == "dense" else GraphNet(name)


def forecast(model, x, layout, cut=None):
    """Rebuild all hidden state for each view. No cached unmasked context."""
    observed = x.clone()
    observed[:, c.MASKED, :] = 0
    typical = model(observed, layout, cut)[:, :1]
    future = model(x, layout, cut)[:, 1:]
    return torch.cat([typical, future], axis=1)
