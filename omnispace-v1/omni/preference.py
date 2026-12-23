"""Non-authoritative personal-goal hypotheses. Explicit settings always take precedence."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import sumprod

from .light import logistic
from .series import HISTORY, INTENT, NAMES, select_view

# Distinct from the confidence threshold for classifying a scored probability.
COVERAGE_MARGIN = 0.12
# Local features for the independent, regularized comparator.
CONTEXT = (
    "late",
    "weekend",
    "outside",
    "bath_occupied",
    "water",
    "door",
    "humidity",
    "temperature",
    "end_age",
    "heating",
    "vent",
    "drying",
)


def history_counts(x):
    known = [
        step[NAMES.index("return30")][0] for step in x[:HISTORY] if step[NAMES.index("return30")][1]
    ]
    return sum(v > 0 for v in known), len(known)


def compact(x):
    result = []
    for k in CONTEXT:
        value, valid, _, _ = x[-1][NAMES.index(k)]
        result.extend([float(value), float(valid)])
    yes, n = history_counts(x)
    return result + [(2 * yes - n) / (n + 3), n / HISTORY]


def predict_preference(head, x, graph=None):
    if head["feature"] == "frozen":
        from .net_runtime import _encode

        if not graph or graph.get("variant") != head["encoder"]:
            raise ValueError("缺少冻结的编码器")
        vector = _encode(graph, select_view(x), frozenset(), None)
    elif head["feature"] == "compact":
        vector = compact(x)
    else:
        raise ValueError("不支持的独立预测头")
    return {
        k: logistic(row["bias"] + sumprod(row["weight"], vector))
        for k, row in zip(INTENT, head["lines"], strict=True)
    }


@dataclass(frozen=True)
class Hypothesis:
    goal: float
    value: float
    delay10: float
    goal_basis: str
    value_basis: str
    timing_basis: str
    review: bool

    def record(self):
        result = asdict(self)
        result["decided"] = {k: abs(result[k] - 0.5) >= COVERAGE_MARGIN for k in INTENT}
        return result


def hypothesize(yes, total, preference, *, eligible, proposed=None):
    """Score a shadow review. No branch can change permissions or send a reminder."""
    if not 0 <= yes <= total <= HISTORY:
        raise ValueError("历史计数越界")
    # Returning promptly is a weak clue only. Long delays do not imply consent.
    hint = 0.5 + 0.22 * (2 * yes - total) / (total + 2)
    g, v, t = hint, 0.5, 0.5
    gb, vb, tb = "behavior" if total else "unknown", "unknown", "unknown"
    if proposed is not None:
        if any(not 0 <= proposed[k] <= 1 for k in INTENT):
            raise ValueError("预测无效")
        g = 0.25 * hint + 0.75 * proposed["goal"]
        v, t = proposed["value"], proposed["delay10"]
        gb = vb = tb = "model"
    allow = None
    if preference is not None:
        allow = preference["remind"]
        if preference["goal"] is not None:
            g = 0.9 if preference["goal"] == "off_after_bath" else 0.1
            gb = "memory"
        if allow is not None:
            v = 0.9 if allow else 0.1
            vb = "memory"
        if preference["minutes"] is not None:
            t = 0.9 if preference["minutes"] == 10 else 0.1
            tb = "memory"
    # A candidate for internal review, even here explicit refusal prevails.
    review = bool(eligible and allow is not False and g >= 0.5 + COVERAGE_MARGIN and v >= 0.5)
    return Hypothesis(float(g), float(v), float(t), gb, vb, tb, review)
