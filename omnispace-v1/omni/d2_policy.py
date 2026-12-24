"""One-pass shadow decisions from an already frozen, local model. Pure Python."""

from __future__ import annotations

from math import isfinite, sumprod

from .d2 import FEATURES, FOLLOW, SLOTS, gate
from .light import adjust, logistic

CAPS = (7, 7, 3, 1, 3) + (1,) * (len(FEATURES) - 5)
MODELS = ("usual", "quick", "appraisal", "linear", "trees", "dr", "aware")
ARMS = ("first", "uniform", "agent", *MODELS)
BENCHMARK = "agent"
PENALTY = 20.0  # minutes per conditional probability unit in one sensitivity policy
SCHEMA = "simulated-d2/v1"


def combine(raw):
    """Shared scalar/array definitions for all fitted policies."""
    return dict(
        usual=raw["quiet"],
        quick=-raw["remind"],
        appraisal=raw["helpful"],
        linear=raw["linear_quiet"] - raw["linear_remind"],
        trees=raw["quiet"] - raw["remind"],
        dr=raw["contrast"],
        aware=raw["quiet"] - raw["remind"] - PENALTY * (1 - raw["helpful"]),
    )


def agent(values):
    """Preference + earlier history; no access to feedback from this trial."""
    x = dict(zip(FEATURES, values, strict=True))
    return (
        (x["preference_off"] > 0)
        & ((x["prior_missed"] > 0) | (x["prior_late"] >= 3))
        & (x["interrupted"] == 0)
        & (x["watching_together"] == 0)
    )


def inputs(values):
    return (
        isinstance(values, (list, tuple))
        and len(values) == len(FEATURES)
        and all(type(x) is int and 0 <= x <= cap for x, cap in zip(values, CAPS, strict=True))
    )


def _tree(nodes, values):
    index = 0
    for _ in range(len(nodes)):
        feature, threshold, left, right, leaf = nodes[index]
        if left == right == 0:
            return leaf
        if (
            not 0 <= feature < len(FEATURES)
            or not isfinite(threshold)
            or not index < left < len(nodes)
            or not index < right < len(nodes)
            or left == right
        ):
            raise ValueError("树分支越界")
        index = left if values[feature] <= threshold else right
    raise ValueError("没有有效叶节点")


def predict(head, values):
    if "rate" in head:
        y = head["rate"]
    else:
        if "linear" not in head and not head.get("trees"):
            raise ValueError("模型为空")
        raw = (
            sumprod(values, head["linear"])
            if "linear" in head
            else sum(_tree(tree, values) for tree in head["trees"])
        ) + head["bias"]
        if not isfinite(raw):
            raise ValueError("模型输出无效")
        y = adjust(logistic(raw), head["scale"]) if "scale" in head else raw
    if type(y) not in (float, int) or not isfinite(y):
        raise ValueError("缺少模型输出")
    return float(y)


def forecast(bundle, values):
    if not inputs(values) or bundle["format"] != SCHEMA or list(FEATURES) != bundle["features"]:
        raise ValueError("无法确认模型和输入版本")
    raw = {}
    for key, head in bundle["heads"].items():
        v = predict(head, values)
        if key == "helpful":
            if not 0 <= v <= 1:
                raise ValueError("评价概率超出范围")
        else:
            v = min(FOLLOW, max(-FOLLOW if key == "contrast" else 0, v))
        raw[key] = v
    return raw


def decide(bundle, arm, values, facts, slot, uniform, *, used=False):
    """Suggest at most once. The result cannot be passed to a device or message sender."""
    if (
        arm not in ARMS
        or any(type(i) is not int or not 0 <= i < SLOTS for i in (slot, uniform))
        or type(used) is not bool
    ):
        raise ValueError("候选策略、时段或预算无效")
    blocked = gate(facts)
    if blocked != "open" or used:
        return dict(pick=False, reason=blocked if blocked != "open" else "spent")
    if not inputs(values):
        return dict(pick=False, reason="missing")
    last = slot == SLOTS - 1
    if arm == "first":
        return dict(pick=True, reason="first")
    if arm == "uniform":
        return dict(pick=slot >= uniform, reason="schedule")
    if arm == "agent":
        return dict(pick=last or agent(values), reason="last" if last else "memory")
    try:
        raw = forecast(bundle, values)
        score = combine(raw)[arm]
        cutoff = None if last else bundle["prices"][arm][slot]
        if not last and not isfinite(cutoff):
            raise ValueError("阈值无效")
        return dict(
            pick=last or score >= cutoff,
            reason="last" if last else "comparison",
            score=score,
            cutoff=cutoff,
            raw=raw,
        )
    except (ArithmeticError, AttributeError, IndexError, KeyError, TypeError, ValueError):
        return dict(pick=False, reason="no_model")
