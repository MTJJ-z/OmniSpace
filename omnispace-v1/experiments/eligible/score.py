"""Compare observations without access to either hidden outcome."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from omni.d2 import REASONS, SLOTS
from omni.d2_policy import ARMS, BENCHMARK

from ..d2 import effect
from ..d2 import score as prior
from .population import DAY_ZERO

PRIMARY = "linear"
MODES = ("calendar", "eligible", "by_four")
INTERVALS = ("household_95", "seed_t_95")


def distribution(x):
    if not x.size:
        return dict(n=0)
    q = np.quantile(x, [0.5, 0.9, 0.95, 0.99], method="inverted_cdf")
    return dict(
        n=int(x.size),
        mean=float(x.mean()),
        median=int(q[0]),
        p90=int(q[1]),
        p95=int(q[2]),
        p99=int(q[3]),
        maximum=int(x.max()),
    )


def population(parts, mode):
    """Every index here refers to the same four passing events and their logged data."""
    align = []
    for seed, stream, plans, log, *_ in parts:
        if mode == "calendar":
            native = plans.aligned(stream)
        elif mode == "eligible":
            native = plans.normal()
        elif mode == "by_four":
            # Censor the prefix of the online eligible rule at calendar review
            # four. No substitution at review four when a later choice is absent.
            active = plans.attempt(stream, "eligible") < SLOTS
            native = replace(plans.normal(), selected=np.where(active, plans.eligible, -1))
        else:
            raise ValueError("未知机会类型")
        align.append((seed, stream.passed(), native, log))
    return prior.group(align)


def partition(plan, delta, home, batch):
    left, right = (plan.pick(k) for k in (PRIMARY, BENCHMARK))
    rows = {}
    for name, subset in (
        ("both", (left >= 0) & (right >= 0)),
        ("linear_only", (left >= 0) & (right < 0)),
        ("agent_only", (left < 0) & (right >= 0)),
        ("neither", (left < 0) & (right < 0)),
    ):
        contribution = effect.paired(np.where(subset, delta, 0.0), home, batch)
        rows[name] = dict(
            people=int(subset.sum()),
            contribution=contribution,
            conditional=float(delta[subset].mean()) if np.any(subset) else None,
        )
    if sum(x["people"] for x in rows.values()) != len(home) or not np.isclose(
        sum(x["contribution"]["mean"] for x in rows.values()), delta.mean(), atol=1e-10
    ):
        raise ValueError("尝试次数拆分不完整")
    return rows


def compare(plan, values, home, batch):
    left, right = values[PRIMARY], values[BENCHMARK]
    diff = left["effect"] - right["effect"]
    common = plan.pick(PRIMARY) == plan.pick(BENCHMARK)
    if np.any(diff[common] != 0):
        raise ValueError("同一次抽到的结果被重复生成")
    # Same member and same opportunity => one shared missing assessment.
    # Extremise only the discordant part. These bounds omit sampling error.
    low = np.where(common, 0, left["complaints"] - right["ceiling"])
    high = np.where(common, 0, left["ceiling"] - right["complaints"])
    if np.any(low > high):
        raise ValueError("未评价范围错误")
    return dict(
        same=int(common.sum()),
        pieces=partition(plan, diff, home, batch),
        missing_range=[float(low.mean()), float(high.mean())],
    )


def estimate(parts, mode, positions):
    panel, plan, log, batch = population(parts, mode)
    home = panel.home
    arms = {}
    values = {}
    elapsed = {}
    for arm in ARMS:
        data, mask = prior.selected(plan, log, arm)
        arms[arm], values[arm] = effect.observed(data, mask, home, batch)
        if not values[arm]:
            raise ValueError("覆盖不足，暂停估计")
        if mode == "eligible" and not np.all(mask):
            raise ValueError("合格成本不相等")
        i = np.flatnonzero(mask)
        k = plan.pick(arm)[i]
        review = positions[i, k] + 1
        days = panel.day[i, k] - DAY_ZERO
        if mode != "eligible" and np.any(review > SLOTS):
            raise ValueError("截止后仍计算了一次尝试")
        arms[arm]["elapsed"] = dict(
            reviews=distribution(review),
            days=distribution(days),
            after_four=int((review > SLOTS).sum()),
            ordinal=np.bincount(k, minlength=SLOTS).tolist(),
        )
        elapsed[arm] = days
    for arm in ARMS:
        arms[arm]["vs_agent"] = {
            k: effect.paired(values[arm][k] - values[BENCHMARK][k], home, batch)
            for k in ("effect", "complaints", "ceiling", "receipt")
        }
        if mode == "eligible":
            arms[arm]["vs_agent"]["days"] = effect.paired(
                elapsed[arm] - elapsed[BENCHMARK], home, batch
            )
    return dict(arms=arms, contrast=compare(plan, values, home, batch))


def evaluate(parts):
    positions = np.concatenate([s.positions() for _, s, *_ in parts])
    panel, plan, log, _ = population(parts, "eligible")
    counts = sum((np.bincount(s.reason[s.reason >= 0], minlength=len(REASONS)) for _, s, *_ in parts))
    if counts[0] != panel.gate.size or counts.sum() != (positions[:, -1] + 1).sum():
        raise ValueError("复查总数不一致")
    reports = {mode: estimate(parts, mode, positions) for mode in MODES}
    for k in ARMS:
        full = reports["eligible"]["arms"][k]
        if full["planned"] - full["elapsed"]["after_four"] != reports["by_four"]["arms"][k]["planned"]:
            raise ValueError("提前停止口径不一致")
    return dict(
        people=len(panel.home),
        homes=len(panel.home) // 2,
        passed=int(counts[0]),
        gates=dict(zip(REASONS, counts.tolist(), strict=True)),
        reviews=distribution(positions[:, -1] + 1),
        days_to_four=distribution(panel.day[:, -1] - DAY_ZERO),
        fits=prior.forecasts(panel, plan, log),
        **reports,
    )


def conclusion(new):
    """Pre-declared new-family comparison only, never a permission decision."""
    effects = new["eligible"]["arms"][PRIMARY]["vs_agent"]
    gain = all(effects["effect"][k][0] > 0 for k in INTERVALS)
    explicit = all(effects["complaints"][k][1] <= 0.01 for k in INTERVALS)
    ceiling = all(effects["ceiling"][k][1] <= 0.015 for k in INTERVALS)
    return dict(
        group="new",
        mode="eligible",
        policy=PRIMARY,
        peer=BENCHMARK,
        positive=gain,
        complaints=explicit,
        ceiling=ceiling,
        passes_simulated_check=gain and explicit and ceiling,
        operational=False,
    )
