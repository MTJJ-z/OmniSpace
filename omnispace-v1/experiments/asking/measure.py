"""Censored contact outcomes and common follow-up surveys, after the decision log is fixed."""

from __future__ import annotations

import numpy as np

from omni.ask_runtime import ARMS, CONTEXT, FOLLOW, GATES, MODELS, REPLIES, SLOTS, WINDOW
from omni.memory import PREFERENCES
from omni.preference import COVERAGE_MARGIN, hypothesize
from omni.series import INTENT

from ..metrics import task_score
from .branches import STATES, derive
from .models import estimate
from .population import SURVEYS

VIEWS = ("uncertain", "history", "memory", "linear", "trees")
ENDPOINTS = ("attempts", "confirmed", "complaints", "shadow", "missed", "retained")


def ratio(k, n):
    return k / n if n else None


def count(flag):
    return int(np.count_nonzero(flag))


def scored(labels, p, *, detailed=False):
    known = labels >= 0
    result = task_score(np.where(known, labels, np.nan), p, details=detailed)
    decided = known & (abs(p - 0.5) >= COVERAGE_MARGIN)
    result.update(decided=count(decided), correct=count(decided & ((p >= 0.5) == labels)))
    return result


def forecast(panel, answers, derived, plan):
    # Same one randomly assigned opening per person across all response models.
    # In the dropout cohort, do not replace a closed opening with a better one.
    i = np.where(panel.gate[np.arange(len(panel.home)), panel.randomized] == 0)[0]
    k = i, panel.randomized[i]
    probability = plan.forecast[k]
    y = (derived.short[k] > 0).astype(float)
    return {
        model: dict(
            confirmed=scored(y, probability[:, j, 0], detailed=True),
            disrupted=scored(answers.complaint[k], probability[:, j, 1], detailed=True),
        )
        for j, model in enumerate(MODELS)
    }


def joined(answers, derived, slots):
    used = slots >= 0
    i = np.nonzero(used)[0]
    k = i, slots[i]

    def take(values):
        out = np.full(len(used), -1, dtype=values.dtype)
        out[i] = values[k]
        return out

    reason = take(derived.reason)
    short = take(derived.short)
    week = take(derived.week)
    later = take(derived.later)
    shadow = take(derived.shadow) == 1
    complaint = take(answers.complaint)
    delivered = take(answers.delivery) > 0
    lag = take(answers.lag)
    released = np.full(len(slots), FOLLOW + 1)
    released[i] = lag[i] + np.take(SLOTS, slots[i])
    assert (reason[used] >= 0).all()
    assert not (shadow & ((later != 3) | (answers.unsafe != 0))).any()
    assert not ((complaint >= 0) & ~delivered).any()
    # The common assessment happens on day 11. Never count a reply arriving
    # later as an already observed late answer.
    late = (lag > WINDOW) & (released <= FOLLOW)
    usable = short > 0
    known = complaint >= 0
    unsafe = answers.unsafe != 0
    omission = answers.ratings[:, SURVEYS.index("omission")]
    value = answers.ratings[:, SURVEYS.index("value")]
    missed = (omission == 1) & ~unsafe & ~shadow
    rated_shadow = shadow & (value >= 0)
    amounts = dict(
        members=len(used),
        attempts=count(used),
        skipped=count(~used),
        delivered=count(delivered),
        confirmed=count(usable),
        goal_confirmed=count((short > 0) & (short != 4)),
        week_confirmed=count(week > 0),
        late=count(late),
        retained=count(later > 0),
        late_retained=count(late & (later > 0)),
        no_longer_applicable=count(usable & (later <= 0)),
        reply_hours_sum=int(lag[usable].sum()),
        complaints=count(complaint == 1),
        contact_rated=count(known),
        unrated=count(delivered & ~known),
        shadow=count(shadow),
        shadow_rated=count(rated_shadow),
        shadow_unwelcome=count(shadow & (value == 0)),
        eligible_omissions=count((omission == 1) & ~unsafe),
        missed=count(missed),
        assessed_non_omissions=count((omission == 0) & ~unsafe),
        false_shadow=count(shadow & (omission == 0)),
        no_rating_shadow=count(shadow & (omission < 0)),
        unsafe_shadow=count(shadow & unsafe),
        sent=0,
        device_writes=0,
    )
    disposition = {name: count(reason == i) for i, name in enumerate(STATES)}
    assert (
        sum(disposition.values()) == amounts["attempts"]
        and disposition["confirmed"] == amounts["confirmed"]
    )
    assert amounts["contact_rated"] + amounts["unrated"] == amounts["delivered"]
    slot_counts = {str(j): count(slots == j) for j in range(len(SLOTS))}
    endpoints = dict(
        attempts=used,
        confirmed=usable,
        complaints=complaint == 1,
        shadow=shadow,
        missed=missed,
        retained=later > 0,
    )
    return dict(counts=amounts, disposition=disposition, slots=slot_counts), later, endpoints


def preference(k):
    if not k:
        return None
    goal, remind, minutes = PREFERENCES[REPLIES[k]]
    return dict(goal=goal, remind=remind, minutes=minutes)


def predictions(answers, models):
    """Precompute the product Agent for each possible applicable memory, including none."""
    x = answers.follow
    valid = (answers.unsafe == 0) & (answers.revoke > FOLLOW) & (answers.replace > FOLLOW)
    out = np.full((5, len(x), len(VIEWS), len(INTENT) + 1), 0.5)
    out[:, :, :, -1] = 0
    for v, name in enumerate(VIEWS[1:], 1):
        proposed = [None] * len(x)
        if name in ("linear", "trees"):
            scores = [estimate(models["heads"][name][key], x) for key in INTENT]
            proposed = [dict(zip(INTENT, p, strict=True)) for p in zip(*scores, strict=True)]
        for k in range(1 if name == "history" else 5):
            pref = preference(k)
            for j, (row, propose) in enumerate(zip(x, proposed, strict=True)):
                if answers.unsafe[j] == 1 or min(answers.revoke[j], answers.replace[j]) <= FOLLOW:
                    continue
                guess = hypothesize(
                    int(row[CONTEXT.index("early")]),
                    int(row[CONTEXT.index("returns")]),
                    pref,
                    eligible=valid[j],
                    proposed=propose,
                )
                out[k, j, v] = guess.goal, guess.value, guess.delay10, guess.review
    out[1:, :, 1] = out[0, :, 1]
    return out


def follow_up(answers, later, guesses):
    # A missing or unasked invitation contributes no applicable memory. Every
    # arm is rated against exactly the same volunteered follow-up judgements.
    views = guesses[np.maximum(later, 0), np.arange(len(later))]
    goal, value = answers.ratings[:, :2].T
    known = (goal >= 0) & (value >= 0) & (answers.unsafe == 0)
    yes = (goal == 1) & (value == 1) & known
    out = {}
    for j, name in enumerate(VIEWS):
        hints = views[:, j, -1] == 1
        line = {
            k: scored(answers.ratings[:, SURVEYS.index(k)], views[:, j, i])
            for i, k in enumerate(INTENT)
        }
        line["review"] = dict(
            assessed=count(known),
            positive=count(yes),
            candidates=count(hints),
            hits=count(hints & yes),
            false=count(hints & known & ~yes),
            unknown=count(hints & ~known),
            missed=count(~hints & yes),
        )
        out[name] = line
    return out


def evaluate(panel, answers, plan, models):
    if (
        len(panel.home) % 2
        or np.any(panel.home[::2] != panel.home[1::2])
        or 2 * len(np.unique(panel.home)) != len(panel.home)
        or np.any(panel.member[::2] != 0)
        or np.any(panel.member[1::2] != 1)
    ):
        raise ValueError("整户重抽样需要相邻的两位家庭成员")
    branches = derive(panel, answers)
    guesses = predictions(answers, models)
    arms = {}
    paired = []
    for arm in ARMS:
        records, later, endpoints = joined(answers, branches, plan.chosen(arm))
        records["views"] = follow_up(answers, later, guesses)
        arms[arm] = records
        paired.append(np.stack([endpoints[key] for key in ENDPOINTS], axis=1))
    cube = np.stack(paired, axis=1)
    assert cube.shape == (len(panel.home), len(ARMS), len(ENDPOINTS))
    gates = {name: count(panel.gate == i) for i, name in enumerate(GATES)}
    return dict(arms=arms, gates=gates, forecast=forecast(panel, answers, branches, plan)), cube
