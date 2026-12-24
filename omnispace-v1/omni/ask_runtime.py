"""Portable single-opening inference for the synthetic study. No I/O or controller."""

from __future__ import annotations

from math import isfinite, sumprod

from .light import adjust, logistic, tree_value

SLOTS = (0, 72, 144)  # hours since first scheduled opening
WINDOW = 72
WEEK_END = 168
FOLLOW = 264
NEVER = 1000
REPLIES = ("silent", "off", "keep15", "remind10", "quiet", "exception", "unconfirmed")
# Zero is an opportunity. Any other state closes the gate before timing is scored.
GATES = (
    "open",
    "no_app",
    "unknown",
    "occupied",
    "conflict",
    "paused",
    "exception",
    "no_consent",
    "binding",
    "revoked",
)
CONTEXT = (
    "returns",
    "early",
    "late",
    "reopen",
    "door",
    "full_minutes",
    "dialog",
    "single_task",
    "interrupted",
    "away_soon",
    "noisy",
    "weekend",
    "slot",
)
REVIEW = CONTEXT[:-1]
FOLLOW_GATES = ("open", "unknown", "water", "occupied", "off", "paused", "exception")

MODELS = ("mean", "linear", "trees")
# (response classifier, penalty per unit risk among rated contacts, condition continuation on context)
STOPPING = {
    "linear": ("linear", 0.0, False),
    "trees": ("trees", 0.0, False),
    "conditional": ("linear", 0.0, True),
    "considerate": ("linear", 0.4, True),
    "tree_cost": ("trees", 0.4, True),
}

SCHEDULED = ("first", "middle", "last", "uniform")
RULES = ("door", "dialogue")
CANDIDATES = SCHEDULED + RULES + tuple(STOPPING)
ARMS = ("observe",) + CANDIDATES


def estimate(spec, values):
    head = spec["head"]
    if "rate" in head:
        p = head["rate"]
    else:
        change = (
            sumprod(values, head["linear"])
            if "linear" in head
            else sum(tree_value(tree, values) for tree in head["trees"])
        )
        z = change + head["bias"]
        if not isfinite(z) or not all(map(isfinite, spec["scale"])):
            raise ValueError("模型参数无效")
        p = adjust(logistic(z), spec["scale"])
    if not isfinite(p) or not 0 <= p <= 1:
        raise ValueError("概率无效")
    return p


def consider(models, arm, slot, x, gate, assigned, *, used=False):
    """Simulate a timing choice without consuming a budget or inspecting later slots."""
    if arm not in ARMS or type(slot) is not int or not 0 <= slot < len(SLOTS):
        raise ValueError("时段或策略无效")
    if type(gate) is not int or not 0 <= gate < len(GATES):
        raise ValueError("未知门槛")
    if used:
        return dict(take=False, why="used")
    if gate:
        return dict(take=False, why=GATES[gate])
    if arm == "observe":
        return dict(take=False, why="observe")
    if type(assigned) is not int or not 0 <= assigned < len(SLOTS):
        raise ValueError("随机时段无效")
    if len(x) != len(CONTEXT) or x[-1] != slot or not all(isfinite(v) for v in x):
        raise ValueError("观察值不符合当前时段")
    row = dict(zip(CONTEXT, x, strict=True))
    last = slot == len(SLOTS) - 1
    if arm in SCHEDULED:
        target = assigned if arm == "uniform" else SCHEDULED.index(arm)
        return dict(take=bool(slot >= target), why=arm)
    if arm == "door":
        return dict(take=bool(last or (slot >= 1 and row["door"] == 1)), why="last" if last else arm)
    if arm == "dialogue":
        return dict(
            take=bool(last or (row["dialog"] == 1 and row["interrupted"] == 0)),
            why="last" if last else arm,
        )
    if models is None or models.get("features") != list(CONTEXT):
        return dict(take=False, why="unavailable")
    name, penalty, _ = STOPPING[arm]
    method = models["heads"][name]
    event = estimate(method["confirmed"], x)
    risk = estimate(method["disrupted"], x)
    value = event - penalty * risk
    threshold = None
    if not last:
        rule = models["prices"][arm][slot]
        f = rule["bias"] + (sumprod(rule["linear"], x) if "linear" in rule else 0)
        if not isfinite(f) or not -1 <= rule["lower"] <= 1:
            raise ValueError("等待门槛无效")
        threshold = min(1.0, max(rule["lower"], f))
    return dict(
        take=bool(last or value >= threshold),
        why="last" if last else "score",
        confirmed=event,
        disrupted=risk,
        value=value,
        threshold=threshold,
    )
