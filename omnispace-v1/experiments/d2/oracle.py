"""Final synthetic-only audit. Never imported by fitting, selection or scoring."""

from __future__ import annotations

import numpy as np

from omni.d2 import FEATURES, FOLLOW, SLOTS
from omni.d2_policy import ARMS, BENCHMARK

from ..metrics import task_score
from .effect import paired
from .population import RESTART, minutes
from .score import group, validate

SUBSTANTIAL = 10  # a diagnostic threshold, not a goal or a rule


def count(mask):
    return int(np.count_nonzero(mask))


def safety(delivered, positive, chosen):
    exposure = chosen & delivered
    return dict(
        delivered=count(exposure),
        helpful=count(exposure & positive),
        bothered=count(exposure & ~positive),
        blocked_after_choice=count(chosen & ~delivered),
    )


def difference(paths):
    return minutes(paths.quiet) - minutes(paths.remind)


def inspect(parts, observed):
    panel, plan, log, paths, batch = group(parts)
    validate(panel, plan)
    duration = difference(paths)
    early = minutes(paths.quiet, 30) - minutes(paths.remind, 30)
    opened = panel.gate == 0
    reached = (paths.route >= 3) & opened
    new_cycle = (paths.quiet[..., RESTART] == FOLLOW) & (paths.remind[..., RESTART] < FOLLOW)
    rare = panel.x[..., FEATURES.index("extra_guest")] > 0
    # Unobserved, counterfactual positives cannot be used as training labels.
    worthwhile = reached & paths.welcome & (duration >= SUBSTANTIAL)
    population = {}
    for key, rank in (("all", opened), ("guest", opened & rare)):
        ix = reached & rank
        estimates = {}
        for name, actual, guess in (("quiet", paths.quiet, plan.q0), ("remind", paths.remind, plan.q1)):
            estimates[name] = task_score(
                minutes(actual)[rank] / FOLLOW, guess[rank] / FOLLOW, continuous=True
            )
        estimates["appraisal"] = task_score(paths.welcome[ix], plan.appraisal[ix], details=True)
        estimates["beneficial"] = count(worthwhile & rank)
        estimates["episodes"] = count(rank)
        population[key] = estimates
    arms = {}
    masks = {k: (plan.pick(k)[:, None] == np.arange(SLOTS)) for k in ARMS}
    changes = {k: (duration * mask).sum(axis=1) for k, mask in masks.items()}
    base = changes[BENCHMARK]
    for k, chosen in masks.items():
        mask = chosen.any(axis=1)
        gain = changes[k]
        reference = observed["arms"][k]
        truth = float(gain.mean())
        residuals = {}
        if "estimates" in reference:
            estimates = reference["estimates"]
            for method in ("effect", "ips", "direct", "snips", "naive"):
                v = estimates[method]["mean"] if method in estimates else reference[method]
                residuals[method] = v - truth
        served = chosen & reached
        welcome = paths.welcome & served
        actual = chosen & log.assigned
        rated = actual & np.isfinite(log.rating)
        # This pair isolates response selection among the very same delivered
        # messages. It says nothing about non-delivery or real user preference.
        actual_delivery = actual & reached
        explicit_rate = float((log.rating[rated] == 1).mean()) if rated.any() else None
        all_rate = float(paths.welcome[actual_delivery].mean()) if actual_delivery.any() else None
        strength = dict(
            on_schedule=count(chosen & worthwhile),
            missed=count(~chosen & worthwhile),
            unhelpful=count(served & ~paths.welcome),
            no_clear_gain=count(welcome & (duration < SUBSTANTIAL)),
        )
        arms[k] = dict(
            planned=count(mask),
            truth=paired(gain, panel.home, batch),
            vs_agent=paired(gain - base, panel.home, batch),
            error=residuals,
            minutes_30=float((early * chosen).sum() / len(mask)),
            additional_reopens=count(new_cycle & chosen),
            longer=count((duration < 0) & chosen),
            unchanged=count((duration == 0) & chosen),
            quiet_interrupted_before_30=count((minutes(paths.quiet, 30) < 30) & chosen),
            off_wanted=count(paths.unmet & chosen),
            contrary=count(~paths.unmet & served),
            survey_reduction=float(
                (chosen * (paths.survey_quiet.astype(int) - paths.survey_remind)).sum() / len(mask)
            ),
            explicit_rate=explicit_rate,
            actual_delivery_rate=all_rate,
            latent=safety(reached, paths.welcome, chosen),
            benefit=strength,
            rare=dict(
                selected=count(rare & chosen),
                missed=count(rare & worthwhile & ~chosen),
                reached=count(rare & served),
                bothered=count(rare & served & ~paths.welcome),
                minutes=float(duration[rare & chosen].mean()) if (rare & chosen).any() else None,
            ),
        )
    return dict(synthetic_only=True, diagnostic_minutes=SUBSTANTIAL, population=population, arms=arms)
