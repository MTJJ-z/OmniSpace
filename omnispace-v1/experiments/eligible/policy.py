"""Choose once on either clock. Convert indexes only *after* both decisions."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from omni.d2 import SLOTS
from omni.d2_policy import ARMS

from ..asking.ledger import fingerprint, read
from ..d2 import models, score
from ..d2.population import SEEDS, Arrays

ASSETS = Path(__file__).resolve().parents[2] / "data" / "d2"
MANIFEST = "8981a14c6bf0f12b447972d7beef56e09170aba1efe4172789e7fde16e4b8a2c"


def model_hash(seed):
    manifest = ASSETS / "manifest.json"
    if seed not in SEEDS or fingerprint(manifest) != MANIFEST:
        raise ValueError("不属于冻结的 D2 模型")
    target = ASSETS / f"model-{seed}.json.gz"
    sha = json.loads(manifest.read_bytes())[f"model-{seed}"]
    if fingerprint(target) != sha:
        raise ValueError("D2 权重已改变")
    return sha


def frozen(seed):
    model_hash(seed)
    bundle = read(ASSETS / f"model-{seed}.json.gz")
    if bundle.get("seed") != seed:
        raise ValueError("模型与试验批次不符")
    return bundle


@dataclass(frozen=True)
class Plans(Arrays):
    # Stored in native coordinates. Neither clock reuses the other's decisions.
    calendar: np.ndarray
    eligible: np.ndarray
    q0: np.ndarray
    q1: np.ndarray
    appraisal: np.ndarray

    def normal(self):
        return models.Plan(self.eligible, self.q0, self.q1, self.appraisal)

    def aligned(self, stream):
        """Use one shared row of outcomes when the same opportunity was selected."""
        return replace(self.normal(), selected=to_passes(stream, self.calendar))

    def attempt(self, stream, mode):
        if mode == "calendar":
            return self.calendar
        if mode == "eligible":
            return stream.positions()[np.arange(len(stream.home))[:, None], self.eligible]
        raise ValueError("未知复查方式")


def to_passes(stream, selected):
    gate = stream.reason[:, :SLOTS]
    if (
        selected.shape != (len(stream.home), len(ARMS))
        or selected.dtype.kind != "i"
        or np.any((selected < -1) | (selected >= SLOTS))
    ):
        raise ValueError("选择超出日历窗口")
    i, k = np.nonzero(selected >= 0)
    t = selected[i, k]
    if np.any(gate[i, t] != 0) or np.any((selected < 0) & (gate == 0).all(axis=1)[:, None]):
        raise ValueError("在被拦截的时刻尝试或漏记机会")
    out = np.full_like(selected, -1)
    out[i, k] = np.cumsum(gate == 0, axis=1)[i, t] - 1
    return out


def validate(stream, plans):
    score.validate(stream.passed(), plans.normal())
    aligned = plans.aligned(stream)
    i, k = np.nonzero(aligned.selected >= 0)
    if not np.array_equal(stream.positions()[i, aligned.selected[i, k]], plans.calendar[i, k]):
        raise ValueError("两个时钟的索引没有对齐")
    if not np.all(plans.eligible >= 0):
        raise ValueError("合格计数没有做到每人每个候选一次")


def decide(stream, bundle):
    complete = stream.passed()
    calendar = stream.calendar()
    eligible = models.replay(complete, bundle)
    initial = models.replay(calendar, bundle)
    score.validate(calendar, initial)
    # No score on a stopped occasion. For visible rows, the two views of a
    # score must be identical regardless of the position of the intervening vetoes.
    ranks = stream.positions()
    i, j = np.nonzero(ranks < SLOTS)
    for name in ("q0", "q1", "appraisal"):
        a = getattr(eligible, name)[i, j]
        b = getattr(initial, name)[i, ranks[i, j]]
        if not np.allclose(a, b, rtol=0, atol=1e-10):
            raise ValueError("同一候选在两个时钟下的预测出现差异")
    plans = Plans(initial.selected, eligible.selected, eligible.q0, eligible.q1, eligible.appraisal)
    validate(stream, plans)
    return plans
