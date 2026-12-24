"""Forecast-only scoring. Review capacity is allocated before observing labels."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from omni import room_channels as c

from ..metrics import task_score
from .families import SEASONS
from .inputs import Rows

BUDGET = 0.10
RESAMPLES = 2000


def allocate(scores, capacity=BUDGET):
    """Fixed review volume on the full cohort, fractional sharing of boundary ties."""
    n = len(scores)
    if not n or not 0 < capacity <= 1 or not np.isfinite(scores).all():
        raise ValueError("复核预算或分数无效")
    k = max(int(capacity * n), 1)
    threshold = float(np.partition(scores, n - k)[n - k])
    first = scores > threshold
    boundary = scores == threshold
    weight = (k - int(first.sum())) / int(boundary.sum())
    return first.astype(float) + weight * boundary


def review(y, scores):
    weights = allocate(scores)
    yes = y == 1
    no = y == 0
    return dict(
        slots=round(float(weights.sum())),
        hit=float(weights[yes].sum()),
        false_alarm=float(weights[no].sum()),
        unknown=float(weights[~(yes | no)].sum()),
        miss=float((1 - weights)[yes].sum()),
    )


@dataclass(frozen=True)
class Book(Rows):
    """Scoring side only. Household, season and presence of guests are never inputs."""

    y: np.ndarray
    home: np.ndarray
    day: np.ndarray
    season: np.ndarray
    guest: np.ndarray
    neighbour: np.ndarray
    shared: np.ndarray
    edit: np.ndarray
    meter_only: np.ndarray

    def check(self):
        super().check()
        if (
            self.y.shape != (len(self), len(c.TASKS))
            or not np.isin(self.y[~np.isnan(self.y)], (0.0, 1.0)).all()
        ):
            raise ValueError("被核验状态无效")
        if any(v.shape != (len(self),) for k, v in self.arrays().items() if k != "y"):
            raise ValueError("评估分组无效")

    def subsets(self):
        return {
            "guest": self.guest,
            "neighbour": self.neighbour,
            "shared": self.shared,
            "meter_only": self.meter_only,
            **{label: self.season == i for i, label in enumerate(SEASONS)},
            **{label: self.edit == i for i, label in enumerate(c.SCENES)},
        }


def loss(y, scores):
    """Five equally weighted task-wise Brier scores. Missing is never negative."""
    if (
        y.shape != scores.shape
        or not np.isfinite(scores).all()
        or (scores < 0).any()
        or (scores > 1).any()
    ):
        raise ValueError("预测形状或概率不对")
    known = np.isfinite(y)
    counts = known.sum(axis=0)
    total = np.square(np.where(known, y - scores, 0)).sum(axis=0)
    means = np.divide(total, counts, where=counts > 0, out=np.full(y.shape[1], np.nan))
    return {
        "rows": len(y),
        "macro": float(np.mean(means)) if counts.min() > 0 else None,
        "known": [int(n) for n in counts],
        "brier": [float(m) if np.isfinite(m) else None for m in means],
    }


def detailed(y, scores, bins=False):
    summary = loss(y, scores)
    if len(y):
        summary["tasks"] = {
            key: task_score(y[:, i], scores[:, i], details=bins)
            | {"review": review(y[:, i], scores[:, i])}
            for i, key in enumerate(c.TASKS)
        }
    return summary


def describe(book, scores, *, details=False):
    result = {"all": detailed(book.y, scores, True)}
    for label, keep in book.subsets().items():
        method = detailed if details and label in ("guest", "meter_only", "shared") else loss
        result[label] = method(book.y[keep], scores[keep])
    return result


def paired(book, left, right):
    """Preserve each household's entire observed time series for comparison."""
    labels = book.y.astype(float)
    known = np.isfinite(labels)
    diff = np.where(known, np.square(left - labels) - np.square(right - labels), 0)
    homes, idx = np.unique(book.home, return_inverse=True)
    values = np.zeros((len(homes), 2, len(c.TASKS)))
    np.add.at(values[:, 0], idx, diff)
    np.add.at(values[:, 1], idx, known)
    return values


def interval(units, seed=5513, rounds=RESAMPLES):
    """Resample whole homes within each independently generated population.
    The across-seed t interval captures an additional source of instability.
    """
    if not units:
        raise ValueError("没有配对家庭")
    from scipy.stats import t

    rng = np.random.default_rng(seed)
    points = []
    draws = np.zeros((rounds, len(c.TASKS)))
    for a in units:
        n = len(a)
        counts = a[:, 1]
        denominator = counts.sum(0)
        if n < 2 or (denominator == 0).any():
            raise ValueError("完整家庭或标签不足")
        points.append(a[:, 0].sum(0) / denominator)
        w = rng.multinomial(n, np.full(n, 1 / n), size=rounds)
        total = w @ counts
        draws += np.divide(w @ a[:, 0], total, out=np.full_like(total, np.nan), where=total > 0)
    draws /= len(units)
    estimates = np.asarray(points)
    means = estimates.mean(1)
    center = float(means.mean())
    ci = None
    if len(units) > 1:
        half = float(t.ppf(0.975, len(units) - 1) * means.std(ddof=1) / np.sqrt(len(units)))
        ci = [center - half, center + half]
    return dict(
        delta=center,
        seeds=means.tolist(),
        households=sum(len(a) for a in units),
        rounds=rounds,
        home95=np.nanquantile(draws.mean(1), [0.025, 0.975]).tolist(),
        seed95=ci,
        by_task=estimates.mean(0).tolist(),
        by_task95=np.nanquantile(draws, [0.025, 0.975], axis=0).T.tolist(),
    )
