"""Hidden potential outcomes. Import only after the observed report is sealed."""

from __future__ import annotations

import numpy as np

from omni.d2 import FEATURES, FOLLOW, SLOTS
from omni.d2_policy import ARMS, BENCHMARK

from ..d2 import oracle
from ..d2.effect import paired
from ..d2.population import RESTART, minutes
from ..d2.score import concatenate
from .score import MODES, PRIMARY, partition, population


def inspect(parts, report):
    hidden = concatenate([p[-1] for p in parts])
    delta = minutes(hidden.quiet) - minutes(hidden.remind)
    delivered = hidden.route >= 3
    unwanted = delivered & ~hidden.welcome
    beneficial = delivered & hidden.welcome & (delta >= oracle.SUBSTANTIAL)
    reopened = (hidden.quiet[..., RESTART] == FOLLOW) & (hidden.remind[..., RESTART] < FOLLOW)
    passed_inputs = [
        (seed, s.passed(), plans.normal(), log, truth) for seed, s, plans, log, truth in parts
    ]
    reference = oracle.inspect(passed_inputs, report["eligible"])
    positions = np.concatenate([s.positions() for _, s, *_ in parts])
    table = {}
    for mode in MODES:
        panel, plan, _, batch = population(parts, mode)
        visible = np.ones_like(delta, dtype=bool) if mode == "eligible" else positions < SLOTS
        rare = panel.x[..., FEATURES.index("extra_guest")] == 1
        gain = {}
        harm = {}
        summaries = {}
        for arm in ARMS:
            mask = plan.pick(arm)[:, None] == np.arange(SLOTS)
            if np.any(mask & ~visible):
                raise ValueError("模拟核验使用了窗口外的机会")
            gain[arm] = (mask * delta).sum(axis=1)
            harm[arm] = (mask & unwanted).sum(axis=1)
            estimate = report[mode]["arms"][arm]

            def count(condition, choices=mask):
                return int(np.count_nonzero(condition & choices))

            summaries[arm] = dict(
                attempts=int(mask.sum()),
                delivered=count(delivered),
                shorter=count(delta > 0),
                longer=count(delta < 0),
                unchanged=count(delta == 0),
                new_cycle=count(reopened),
                unwelcome=count(unwanted),
                caught=count(beneficial),
                missed=count(~mask & beneficial, visible),
                rare_attempts=count(rare),
                rare_caught=count(rare & beneficial),
                rare_missed=count(~mask & beneficial & rare, visible),
                rare_unwelcome=count(rare & unwanted),
                truth=paired(gain[arm], panel.home, batch),
                estimator_error=estimate["estimates"]["effect"]["mean"] - float(gain[arm].mean()),
            )
            if estimate["planned"] != int(mask.sum()):
                raise ValueError("核验改动了计划")
            if mode == "eligible":
                original = reference["arms"][arm]
                if (
                    original["truth"] != summaries[arm]["truth"]
                    or original["benefit"]["missed"] != summaries[arm]["missed"]
                    or original["latent"]["bothered"] != summaries[arm]["unwelcome"]
                ):
                    raise ValueError("独立核算与冻结评分不一致")
        for arm in ARMS:
            summaries[arm]["vs_agent"] = paired(gain[arm] - gain[BENCHMARK], panel.home, batch)
            summaries[arm]["harm_vs_agent"] = paired(harm[arm] - harm[BENCHMARK], panel.home, batch)
        table[mode] = dict(
            arms=summaries,
            opportunities=int(visible.sum()),
            potential=int((beneficial & visible).sum()),
            rare=int((rare & visible).sum()),
            rare_potential=int((rare & visible & beneficial).sum()),
            pieces=partition(plan, gain[PRIMARY] - gain[BENCHMARK], panel.home, batch),
        )
    return dict(
        synthetic_only=True,
        threshold_minutes=oracle.SUBSTANTIAL,
        population=reference["population"],
        **table,
    )
