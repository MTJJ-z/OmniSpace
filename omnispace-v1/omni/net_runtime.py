"""Pure Python inference for the frozen graph models, with optional edge diagnostics."""

from __future__ import annotations

import math
from functools import lru_cache

from .graph import BLOCKS, VARIANTS, WIDTH, topology
from .light import adjust, logistic
from .series import ACTION, HISTORY, NAMES, RELATIONS, TASKS, select_view


def _act(v):
    return [x * logistic(x) for x in v]


def _flat(rows):
    return [x for row in rows for x in row]


def _linear(p, name, v):
    w = p[name + ".weight"]
    result = [math.sumprod(row, v) for row in w]
    bias = p.get(name + ".bias")
    if bias is None:
        return result
    return [x + b for x, b in zip(result, bias, strict=True)]


@lru_cache(maxsize=2)
def _layout(kind):
    membership, pool, links = topology(kind)
    return membership, len(pool), links


def _encode(model, series, off, monitor):
    p = model["parameters"]
    variant = model["variant"]
    features = []
    for i in range(len(NAMES)):
        rows = [step[i] for step in series]
        n = sum(row[1] for row in rows[:HISTORY])
        total = sum(row[0] for row in rows[:HISTORY])
        features.append([*_flat(rows), total / max(n, 1), n / HISTORY])
    if variant == "dense":
        hidden = _act(_linear(p, "encoder.flat.0", _flat(features)))
        return _act(_linear(p, "encoder.flat.3", hidden))
    kind, relations = variant.split("_")
    membership, size, links = _layout(kind)
    local = []
    h = [[0.0] * WIDTH for _ in range(size)]
    fresh = [0.0] * size
    for i, k in enumerate(membership):
        z = _linear(p, "encoder.temporal", features[i])
        emb = p["encoder.channel"][i]
        row = _act([a + b for a, b in zip(z, emb, strict=True)])
        local.append(row)
        count = membership.count(k)
        for j, c in enumerate(row):
            h[k][j] += c / count
        obs = series[-1][i]
        fresh[k] += obs[1] * (1 - obs[2]) / count
    beta = p.get("encoder.beta", [])
    weights = [math.exp(2 * math.tanh(v)) for v in beta]
    for i in range(BLOCKS):
        new = [_linear(p, f"encoder.blocks.{i}", v) for v in h]
        if relations != "local":
            if relations == "gate":
                a, b = p["encoder.fresh"]
                src = [_linear(p, "encoder.emit", v)[0] + a * fresh[j] for j, v in enumerate(h)]
                dst = [_linear(p, "encoder.receive", v)[0] + b * fresh[j] for j, v in enumerate(h)]
            totals = [[0.0] * WIDTH for _ in range(size)]
            for s, t, edge, rel, w in links:
                gain = weights[rel] if weights else 1.0
                if relations == "gate":
                    gain *= 2 * logistic(src[s] + dst[t])
                if edge in off:
                    gain = 0
                if monitor is not None:
                    monitor[edge].append(gain)
                scale = w * gain
                for j, c in enumerate(h[s]):
                    totals[t][j] += c * scale
            for k, v in enumerate(totals):
                msg = _linear(p, f"encoder.messages.{i}", v)
                for j, c in enumerate(msg):
                    new[k][j] += c
        h = [
            [a + b for a, b in zip(row, _act(change), strict=True)]
            for row, change in zip(h, new, strict=True)
        ]
    summary = [*_flat(local), *_flat(h[k] for k in membership)]
    return _act(_linear(p, "encoder.readout.0", summary))


def score_graph(model, x, action="quiet", *, drop=(), edge_drop=(), calibrated=True, gates=None):
    """Recompute both paths from visible observations; no mutation, cache of examples or actions."""
    if model["format"] != "graph-v1" or model.get("variant") not in VARIANTS or action not in ACTION:
        raise ValueError("版本或分支不匹配")
    off = frozenset(edge_drop)
    if not off.issubset(range(len(RELATIONS))):
        raise ValueError("图上没有该边")
    monitor = [[] for _ in RELATIONS] if gates is not None else None
    p = model["parameters"]
    hidden = _encode(model, select_view(x, typical=True, drop=drop), off, None)
    typical = _linear(p, "typical", hidden)
    h = _encode(model, select_view(x, drop=drop), off, monitor)
    a = [float(k == action) for k in ACTION]
    future = _linear(p, "future.2", _act(_linear(p, "future.0", h + a)))
    intent = _linear(p, "intent.3", _act(_linear(p, "intent.0", h)))
    if gates is not None:
        for i, trace in enumerate(monitor):
            if trace:
                gates[i] = sum(trace) / len(trace)
    values = map(logistic, typical + future + intent)
    if calibrated:
        values = (adjust(z, line) for z, line in zip(values, model["calibration"], strict=True))
    return dict(zip(TASKS, values, strict=True))
