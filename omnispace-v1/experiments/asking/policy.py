"""One-pass stopping rules. No access to simulated responses or later observations."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .models import MODELS, STOPPING, price, response_scores
from .population import CONTEXT, SLOTS, Arrays

SCHEDULED = ("first", "middle", "last", "uniform")
RULES = ("door", "dialogue")
CANDIDATES = SCHEDULED + RULES + tuple(STOPPING)
ARMS = ("observe",) + CANDIDATES


@dataclass(frozen=True)
class Decisions(Arrays):
    choice: np.ndarray  # [member, policy] selected slot, -1 for no attempt
    forecast: np.ndarray  # [member, slot, classifier, confirmed/disrupted], NaN behind a closed gate
    threshold: np.ndarray  # [member, slot, stopping rule], NaN for last or closed slot

    def chosen(self, arm):
        return self.choice[:, ARMS.index(arm)]


def current(models, x, j, randomized):
    if not 0 <= j < len(SLOTS) or (x[:, CONTEXT.index("slot")] != j).any():
        raise ValueError("机会顺序错误")
    if not np.isfinite(x).all() or list(CONTEXT) != models["features"] or x.shape[1] != len(CONTEXT):
        raise ValueError("输入状态不完整")
    last = j == len(SLOTS) - 1
    decisions = {
        "observe": np.zeros(len(x), bool),
        "first": np.ones(len(x), bool),
        "middle": np.full(len(x), j >= 1),
        "last": np.full(len(x), last),
        "uniform": randomized <= j,
        "door": last | ((j >= 1) & (x[:, CONTEXT.index("door")] == 1)),
        "dialogue": last
        | ((x[:, CONTEXT.index("dialog")] == 1) & (x[:, CONTEXT.index("interrupted")] == 0)),
    }
    scores = response_scores(models["heads"], x)
    thresholds = np.full((len(x), len(STOPPING)), np.nan)
    for k, (arm, (name, penalty, _)) in enumerate(STOPPING.items()):
        if last:
            decisions[arm] = np.ones(len(x), bool)
            continue
        confirmed, risk = scores[name]
        thresholds[:, k] = price(models["prices"][arm][j], x)
        decisions[arm] = confirmed - penalty * risk >= thresholds[:, k]
    stack = np.stack([np.column_stack(scores[name]) for name in MODELS], axis=1)
    return np.column_stack([decisions[a] for a in ARMS]), stack, thresholds


def replay(panel, models, *, through=None):
    if through is None:
        through = len(SLOTS)
    if not 0 <= through <= len(SLOTS):
        raise ValueError("不能使用未出现的时段")
    n = len(panel.x)
    choice = np.full((n, len(ARMS)), -1, dtype=np.int8)
    forecast = np.full((n, len(SLOTS), len(MODELS), 2), np.nan)
    threshold = np.full((n, len(SLOTS), len(STOPPING)), np.nan)
    for j in range(through):
        available = panel.gate[:, j] == 0
        if not available.any():
            continue
        stop, scores, prices = current(models, panel.x[available, j], j, panel.randomized[available])
        choice[available] = np.where(stop & (choice[available] < 0), j, choice[available])
        forecast[available, j] = scores
        threshold[available, j] = prices
    assert (choice[:, 0] == -1).all()
    i, k = np.where(choice >= 0)
    assert (panel.gate[i, choice[i, k]] == 0).all()
    if through == len(SLOTS):
        assert (choice[~panel.gate.any(axis=1), 1:] >= 0).all()
    return Decisions(choice, forecast, threshold)
