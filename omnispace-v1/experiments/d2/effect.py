"""Estimates on a single realized branch per opportunity, without access to oracles.

The unit is one enrollee with at most one chosen D2. A policy selecting no
opportunity for a member has exactly zero incremental effect versus quiet.
For that member, no propensity, outcome or residual is imputed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import t as student_t

from omni.d2 import DELIVERY, FOLLOW, MIN_PROBABILITY, RATING_HOURS

MIN_EFFECTIVE = 40


def support(a, p, *, minimum=MIN_EFFECTIVE):
    """Check for assignment support, never delivery/answer support."""
    if type(minimum) is not int or minimum < 1:
        raise ValueError("有效样本量门槛须为正整数")
    if a.ndim != 1 or a.dtype.kind != "b" or p.shape != a.shape or p.dtype.kind != "f":
        raise ValueError("需要逐次布尔选择及事前选择概率")
    if len(a) == 0:
        return {"status": "no_opportunity"}
    if not np.isfinite(p).all() or np.any((p < 0) | (p > 1)):
        return {"status": "unknown_probability"}
    if np.any((p == 0) | (p == 1)):
        return {"status": "no_overlap"}
    if np.any((p < MIN_PROBABILITY) | (p > 1 - MIN_PROBABILITY)):
        return {"status": "weak_overlap"}
    sizes = {}
    for key, w in (("quiet", 1 / (1 - p[~a])), ("remind", 1 / p[a])):
        sizes[key] = float(w.sum() ** 2 / (w @ w)) if len(w) else 0.0
    return dict(
        status="supported" if min(sizes.values()) >= minimum else "small_sample",
        effective=sizes,
        minimum=float(p.min()),
        maximum=float(p.max()),
    )


def residual(a, p, y, q0, q1):
    """Doubly robust pseudo-outcome. Positive means fewer minutes after assignment."""
    if (
        a.dtype.kind != "b"
        or p.dtype.kind != "f"
        or any(x.shape != a.shape or not np.isfinite(x).all() for x in (p, y, q0, q1))
        or np.any(p < MIN_PROBABILITY)
        or np.any(p > 1 - MIN_PROBABILITY)
    ):
        raise ValueError("行动不覆盖、缺少结果或预估不可用")
    return q0 - q1 + np.where(a, -(y - q1) / p, (y - q0) / (1 - p))


def paired(x, home, batch):
    """Two independent uncertainty summaries, clustering the two members together."""
    if x.ndim != 1 or home.shape != x.shape or batch.shape != x.shape or not np.isfinite(x).all():
        raise ValueError("需要完整的成对向量")
    households, first, inv = np.unique(home, return_index=True, return_inverse=True)
    if len(households) < 2 or np.any(np.bincount(inv) != 2):
        raise ValueError("每户须包含两名成员")
    seeds, index = np.unique(batch, return_inverse=True)
    if np.ptp(np.bincount(index)) or not np.array_equal(index[first][inv], index):
        raise ValueError("批次不均衡或家庭跨批次")
    # Fixed models. Household sandwich variance, conditional on these seeds.
    centers = np.bincount(index, weights=x) / np.bincount(index)
    clusters = np.bincount(inv, weights=x - centers[index]) / 2
    n = len(clusters)
    if n <= len(seeds):
        raise ValueError("每批至少需要两个家庭")
    se = np.sqrt((clusters @ clusters) / ((n - len(seeds)) * n))
    mean = float(x.mean())

    def interval(half):
        return [float(mean - half), float(mean + half)]

    out = dict(mean=mean, household_95=interval(1.96 * se), per_seed=centers.tolist())
    if len(seeds) > 1:
        half = student_t.ppf(0.975, len(seeds) - 1) * centers.std(ddof=1) / np.sqrt(len(seeds))
        out["seed_t_95"] = interval(half)
    return out


def average(x, w):
    denom = float(w.sum())
    if denom <= 0:
        return None
    return float(w @ x / denom)


def bounds(y, w, upper):
    """SNIPS plug-in identification bounds, without assuming ignorable missingness."""
    present = np.isfinite(y)
    if np.any((y[present] < 0) | (y[present] > upper)) or np.isinf(y).any():
        raise ValueError("端点越界")
    return dict(
        n=int((w > 0).sum()),
        known=int(((w > 0) & present).sum()),
        responders_only=average(y[present], w[present]),
        lower=average(np.where(present, y, 0.0), w),
        upper=average(np.where(present, y, upper), w),
    )


def missing(y, w0, w1, upper):
    quiet = bounds(y, w0, upper)
    remind = bounds(y, w1, upper)
    if quiet["lower"] is None or remind["lower"] is None:
        raise ValueError("两组均须有覆盖")
    return dict(
        quiet=quiet,
        remind=remind,
        reduction=[quiet["lower"] - remind["upper"], quiet["upper"] - remind["lower"]],
    )


@dataclass(frozen=True)
class Counter:
    """All arrays below include only chosen opportunities, before outcome masking."""

    a: np.ndarray
    p: np.ndarray
    minutes: np.ndarray
    early: np.ndarray
    reopen: np.ndarray
    q0: np.ndarray
    q1: np.ndarray
    route: np.ndarray
    rating: np.ndarray
    hours: np.ndarray
    survey: np.ndarray
    gap: np.ndarray


def observed(data, mask, home, batch, *, minimum=MIN_EFFECTIVE):
    if mask.shape != home.shape or mask.dtype.kind != "b" or len(data.a) != mask.sum():
        raise ValueError("选择与参与者不一致")
    for key in Counter.__annotations__:
        if getattr(data, key).shape != data.a.shape:
            raise ValueError("选择分支未对齐")
    check = support(data.a, data.p, minimum=minimum)
    report = dict(people=len(home), planned=int(mask.sum()), support=check)
    if check["status"] != "supported":
        return report, {}
    a, p, y = data.a, data.p, data.minutes
    if (
        np.any((y < 0) | (y > FOLLOW))
        or not np.array_equal(a, data.route != 0)
        or np.any((data.route < 3) & np.isfinite(data.rating))
    ):
        raise ValueError("结果不属于当前分支")
    known = ~np.isnan(data.rating)
    if (
        data.route.dtype.kind not in "iu"
        or np.any((data.route < 0) | (data.route >= len(DELIVERY)))
        or not np.isin(data.rating[known], (-1.0, 1.0)).all()
        or np.any(~known & (data.hours != -1))
        or np.any(known & ((data.hours < 0) | (data.hours > RATING_HOURS)))
        or data.gap.dtype.kind != "b"
        or np.any(~np.isfinite(data.early) | (data.early < 0) | (data.early > 30) | (data.early > y))
        or data.reopen.dtype.kind != "b"
    ):
        raise ValueError("分支缺测或反馈标记不一致")
    w0 = (~a) / (1 - p)
    w1 = a / p

    def all_people(values):
        out = np.zeros(len(mask))
        out[mask] = values
        return out

    def fraction(x, w):
        return average(x.astype(float), w) * float(mask.mean())

    def snips(x):
        return fraction(x, w0) - fraction(x, w1)

    reached = data.route >= 3
    rated = np.isfinite(data.rating)
    bad = data.rating == -1
    unknown = reached & ~rated

    def ratings(by):
        seen = rated & (data.hours <= by)
        return dict(
            hours=int(by),
            rated=int(seen.sum()),
            helpful=int((seen & ~bad).sum()),
            bothered=int((seen & bad).sum()),
            unknown=int((reached & ~seen).sum()),
        )

    influences = dict(
        effect=all_people(residual(a, p, y, data.q0, data.q1)),
        ips=all_people((w0 - w1) * y),
        direct=all_people(data.q0 - data.q1),
        complaints=all_people(w1 * bad),
        ceiling=all_people(w1 * (bad | unknown)),
        receipt=all_people(w1 * reached),
    )
    # Only common outcomes support a between-arm comparison. The appraisal
    # lives on the reminder arm, with uncertainty for every unrated receipt.
    appraisal = bounds(np.where(rated, bad.astype(float), np.nan), w1 * reached, 1)
    report.update(
        estimates={k: paired(v, home, batch) for k, v in influences.items()},
        naive=float((y[~a].mean() - y[a].mean()) * mask.mean()),
        snips=snips(y),
        first_30=snips(data.early),
        reopens=snips(data.reopen),
        reached=int(reached.sum()),
        assigned=int(a.sum()),
        not_sent=int((data.route == 1).sum()),
        failed=int((data.route == 2).sum()),
        read=int((data.route == 4).sum()),
        complaints_per_person=[fraction(bad, w1), fraction(bad | unknown, w1)],
        complaints_per_receipt=appraisal,
        ratings=[ratings(h) for h in (0, 12, 36, RATING_HOURS)],
        survey=missing(data.survey, w0, w1, 1),
        outage=missing(np.where(data.gap, np.nan, y), w0, w1, FOLLOW),
    )
    return report, influences
