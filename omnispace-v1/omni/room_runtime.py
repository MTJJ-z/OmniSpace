"""Pure Python inference for the paired, synthetic two-bathroom study.

Only resolved observations enter this module. Feedback, scoring books and
household identifiers live elsewhere. No mutable hidden state is retained.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import chain

from . import room_channels as c
from . import room_graph as g
from .light import adjust, logistic, single, tree_value

LIGHT = ("mean", "persist", "linear", "trees")


def sample(role, value, age, status):
    if type(status) is not int or status not in range(len(c.STATUS)):
        raise ValueError("未识别的测量状态")
    if status != c.OK:
        if value is not None or age is not None:
            raise ValueError("不可用的观测不应附带数值或时间")
        return c.frame(role, 0, 0, status)
    if (
        type(value) not in (float, int)
        or not math.isfinite(value)
        or type(age) is not int
        or not 0 <= age <= c.TTL
        or role == "humidity"
        and not 0 <= value <= 100
        or role == "power"
        and value < 0
        or role == "late"
        and not 0 <= value < 24
        or role not in (*c.UNITS, "late")
        and value not in (0, 1)
    ):
        raise ValueError("观测不在可用范围")
    # Preserve the two intermediate float32 roundings at tree split boundaries.
    center, scale = c.SCALE[role]
    normalized = single(single(single(value) - center) / scale)
    return (
        min(4.0, max(-4.0, normalized)),
        single(age / c.TTL),
        *(float(k == status) for k in range(len(c.STATUS))),
    )


@dataclass(frozen=True)
class Context:
    layout: int
    x: tuple
    typical: bool

    @classmethod
    def encode(cls, layout, rows, *, typical):
        if (
            type(typical) is not bool
            or type(layout) is not int
            or not 0 <= layout < c.LAYOUTS
            or len(rows) != c.COUNT
        ):
            raise ValueError("房间或观测通道不匹配")
        x = []
        for j, row in enumerate(rows):
            if typical and j in c.MASKED:
                # Discard even missingness and availability before rebuilding history.
                x.append((0.0,) * c.INPUT)
                continue
            if len(row) != c.FRAMES:
                raise ValueError("历史观测长度不符")
            x.append(tuple(chain.from_iterable(sample(c.ROLES[j], *item) for item in row)))
        return cls(layout, tuple(x), typical)

    def flat(self):
        return (*chain.from_iterable(self.x), *(self.layout >> k & 1 for k in range(4)))

    def heads(self):
        return (0,) if self.typical else range(1, len(c.TASKS))


def light(model, ctx):
    name = model["name"]
    if name in ("mean", "persist"):
        last = ctx.x[c.TARGET][-len(c.FIELDS) :]
        if name == "persist" and not ctx.typical and last[2]:
            return {j: (last[0] + 1.0) / 2 for j in ctx.heads()}
        return {j: model["rate"][j] for j in ctx.heads()}
    flat = ctx.flat()
    out = {}
    for j in ctx.heads():
        row = model["heads"][j]
        if "rate" in row:
            out[j] = row["rate"]
        elif "linear" in row:
            out[j] = logistic(row["bias"] + math.sumprod(flat, row["linear"]))
        else:
            value = row["bias"]
            for tree in row["trees"]:
                value += tree_value(tree, flat)
            out[j] = logistic(value)
    return out


def affine(state, layer, x):
    result = [math.sumprod(row, x) for row in state[layer + ".weight"]]
    if layer + ".bias" in state:
        return [v + bias for v, bias in zip(result, state[layer + ".bias"], strict=True)]
    return result


def silu(t):
    return t * logistic(t)


def scale_row(values):
    """Null entries denote absent directed edges, including the self link."""
    best = max((z for z in values if z is not None), default=0)
    numerators = [math.exp(z - best) if z is not None else 0.0 for z in values]
    total = sum(numerators) or 1
    return [v / total for v in numerators]


def prior(graph, state):
    def score(target, source, rel):
        if rel < 0:
            return None
        value = math.log(g.PRIORS[rel])
        if "beta" in state:
            shifts = [state["beta"][c.TYPE_IDS[i]][c.TYPE_IDS[j]] for i in target for j in source]
            value += state["prior_shift"][rel] + sum(shifts) / len(shifts)
        return value

    return [
        [score(graph.members[i], graph.members[j], rel) for j, rel in enumerate(row)]
        for i, row in enumerate(graph.links)
    ]


def coefficients(state, fixed, h, layer):
    if "beta" not in state or f"query.{layer}.weight" not in state:
        return [scale_row(row) for row in fixed]
    query = [affine(state, f"query.{layer}", v) for v in h]
    key = [affine(state, f"key.{layer}", v) for v in h]
    divisor = math.sqrt(g.KEY)
    return [
        scale_row(
            [
                None if z is None else z + 2 * math.tanh(math.sumprod(query[i], key[j]) / divisor)
                for j, z in enumerate(row)
            ]
        )
        for i, row in enumerate(fixed)
    ]


def local(state, x):
    rows = []
    for j, item in enumerate(x):
        values = affine(state, "history", item)
        kind = c.TYPE_IDS[j]
        rows.append(
            [
                silu(v * gain + shift + area)
                for v, gain, shift, area in zip(
                    values,
                    state["gain"][kind],
                    state["offset"][kind],
                    state["area"][c.ZONES[j]],
                    strict=True,
                )
            ]
        )
    return rows


def combine(weights, h):
    transpose = list(zip(*h, strict=True))
    return [[math.sumprod(w, column) for column in transpose] for w in weights]


def propagate(graph, state, ctx):
    encoded = local(state, ctx.x)
    h = [
        [sum(vals) / len(group) for vals in zip(*(encoded[i] for i in group), strict=True)]
        for group in graph.members
    ]
    fixed = prior(graph, state)
    layers = []
    for k in range(g.DEPTH):
        weights = coefficients(state, fixed, h, k)
        layers.append(weights)
        msg = combine(weights, h)
        next_h = []
        for row, sent in zip(h, msg, strict=True):
            own = affine(state, f"blocks.{k}.own", row)
            add = affine(state, f"blocks.{k}.send", sent)
            next_h.append([v + silu(a + b) for v, a, b in zip(row, own, add, strict=True)])
        h = next_h
    features = encoded[c.TARGET] + h[0] + msg[0]
    y = affine(state, "read.3", [silu(v) for v in affine(state, "read.0", features)])
    return y, [scale_row(row) for row in fixed], layers


def infer(model, ctx: Context, cut=None):
    name = model["name"]
    if model["schema"] != c.SCHEMA or name not in (*g.NEURAL, *LIGHT):
        raise ValueError("参数文件不匹配")
    if cut is not None and (name in LIGHT or name in ("dense", "object_local")):
        raise ValueError("该模型不使用边")
    trace = None
    if name in LIGHT:
        raw = light(model, ctx)
    else:
        state = model["state"]
        if name == "dense":
            logits = affine(state, "layers.3", [silu(v) for v in affine(state, "layers.0", ctx.flat())])
        else:
            unit = name.split("_")[0]
            graph = g.graph(ctx.layout, unit, "all" if name == "object_local" else cut)
            logits, fixed, layers = propagate(graph, state, ctx)
            trace = dict(unit=unit, graph=graph, fixed=fixed, layers=layers)
        raw = {j: logistic(logits[j]) for j in ctx.heads()}
    p = {c.TASKS[j]: adjust(v, model["scale"][j]) for j, v in raw.items()}
    if not all(math.isfinite(v) and 0 <= v <= 1 for v in p.values()):
        raise ValueError("无效的推断结果")
    return p, trace
