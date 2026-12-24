"""Evaluate observed assignments first, lock the choice on two development cohorts."""

from __future__ import annotations

import numpy as np

from omni.d2 import FEATURES, FOLLOW, REASONS, SLOTS
from omni.d2_policy import ARMS, BENCHMARK

from ..metrics import task_score
from . import effect as e
from .population import DEV, RESTART, minutes

# Fixed study choices, never changes to member preferences or permission.
HARM_RISE = 0.01
CEILING_RISE = 0.015
TIE = 0.25
PREFERENCE = (
    "agent",
    "first",
    "uniform",
    "linear",
    "usual",
    "quick",
    "trees",
    "dr",
    "appraisal",
    "aware",
)
assert set(PREFERENCE) == set(ARMS)


def concatenate(rows):
    first = rows[0]
    return type(first)(**{k: np.concatenate([getattr(r, k) for r in rows]) for k in first.export()})


def group(parts):
    """One sealed part per seed, one plan, one observed log and optional oracle."""
    batch = np.concatenate([np.full(len(panel.home), seed) for seed, panel, *_ in parts])
    combined = tuple(concatenate(rows) for rows in zip(*(part[1:] for part in parts), strict=True))
    return *combined, batch


def validate(panel, plan):
    if plan.selected.shape != (len(panel.home), len(ARMS)) or plan.selected.dtype.kind != "i":
        raise ValueError("不匹配的决定矩阵")
    for x in (plan.q0, plan.q1, plan.appraisal):
        maximum = 1 if x is plan.appraisal else FOLLOW
        opened = panel.gate == 0
        if (
            x.shape != opened.shape
            or not np.isnan(x[~opened]).all()
            or not np.isfinite(x[opened]).all()
            or np.any((x[opened] < 0) | (x[opened] > maximum))
        ):
            raise ValueError("无效现场不能给出预测")
    for k in ARMS:
        pick = plan.pick(k)
        i = np.flatnonzero(pick >= 0)
        if (
            np.any((pick < -1) | (pick >= SLOTS))
            or np.any(panel.gate[i, pick[i]])
            or np.any((pick < 0) & ~panel.gate.any(axis=1))
        ):
            raise ValueError("策略没有遵守试验机会")


def selected(plan, log, arm):
    slot = plan.pick(arm)
    mask = slot >= 0
    idx = np.flatnonzero(mask), slot[mask]
    timing = log.timing[idx]
    return e.Counter(
        log.assigned[idx],
        log.propensity[idx],
        minutes(timing),
        minutes(timing, 30),
        timing[:, RESTART] < FOLLOW,
        plan.q0[idx],
        plan.q1[idx],
        log.route[idx],
        log.rating[idx],
        log.hours[idx],
        log.survey[idx],
        log.gap[idx],
    ), mask


def forecasts(panel, plan, log):
    t = minutes(log.timing)
    reviewed = log.route >= 3
    y = np.where(np.isfinite(log.rating), log.rating == 1, np.nan)
    opened = panel.gate == 0
    subgroup = panel.x[..., FEATURES.index("extra_guest")] == 1
    result = {}
    for name, group in (("all", opened), ("guest", opened & subgroup)):
        row = {}
        for key, mask, q in (("quiet", ~log.assigned, plan.q0), ("remind", log.assigned, plan.q1)):
            ix = mask & group
            row[key] = task_score(t[ix] / FOLLOW, q[ix] / FOLLOW, continuous=True)
        ix = group & reviewed
        row["rated"] = task_score(y[ix], plan.appraisal[ix], details=True)
        result[name] = row
    return result


def evaluate(parts):
    panel, plan, log, batch = group(parts)
    validate(panel, plan)
    decisions = {}
    influences = {}
    for arm in ARMS:
        data, mask = selected(plan, log, arm)
        result, vector = e.observed(data, mask, panel.home, batch)
        result["slot"] = np.bincount(plan.pick(arm)[mask], minlength=SLOTS).tolist()
        if vector:
            influences[arm] = vector
        decisions[arm] = result
    if BENCHMARK in influences:
        base = influences[BENCHMARK]
        for arm, values in influences.items():
            decisions[arm]["vs_agent"] = {
                k: e.paired(values[k] - base[k], panel.home, batch)
                for k in ("effect", "complaints", "ceiling", "receipt")
            }
    return dict(
        homes=int(len(panel.home) // 2),
        episodes=int(panel.gate.size),
        gates=dict(
            zip(REASONS, np.bincount(panel.gate.ravel(), minlength=len(REASONS)).tolist(), strict=True)
        ),
        fits=forecasts(panel, plan, log),
        arms=decisions,
        refusals=contrast(selected(plan, log, BENCHMARK)[0]),
    )


def select(scores):
    if set(scores) != set(DEV):
        raise ValueError("选择只允许两个验证分区")
    eligible = {}
    diagnostics = {}
    for arm in PREFERENCE:
        reasons = []
        estimates = []
        for part in DEV:
            row = scores[part]["arms"][arm]
            if row["planned"] != row["people"] or "vs_agent" not in row:
                reasons.append((part, "unsupported"))
                continue
            inter = row["vs_agent"]
            estimate = row["estimates"]["effect"]
            estimates.append(estimate["mean"])
            if estimate["household_95"][0] <= 0:
                reasons.append((part, "uncertain"))
            if inter["complaints"]["mean"] > HARM_RISE:
                reasons.append((part, "complaints"))
            if inter["ceiling"]["mean"] > CEILING_RISE:
                reasons.append((part, "ceiling"))
        mean = float(np.mean(estimates)) if len(estimates) == len(DEV) else None
        diagnostics[arm] = dict(minutes=mean, exclusions=[list(x) for x in reasons])
        if not reasons:
            eligible[arm] = mean
    if eligible:
        highest = max(eligible.values())
        winner = next(k for k, v in eligible.items() if highest - v <= TIE)
    else:
        winner = "quiet"
    return dict(
        winner=winner,
        diagnostics=diagnostics,
        thresholds=dict(tie_minutes=TIE, complaint=HARM_RISE, ceiling=CEILING_RISE),
    )


def contrast(data):
    """Diagnostics with the same selected rows. All are intentionally unusable."""
    return {
        key: e.support(a, p)["status"]
        for key, a, p in (
            ("quiet_only", np.zeros_like(data.a), np.zeros_like(data.p)),
            ("omitted", data.a, np.full_like(data.p, np.nan)),
            ("tiny", data.a, np.full_like(data.p, 0.02)),
            ("no_treated", np.zeros_like(data.a), data.p),
            ("no_opportunity", data.a[:0], data.p[:0]),
        )
    }
