"""Uncertain serving times, unattended cooking, and changing shared-device routines."""

from dataclasses import replace

import numpy as np
from homelearn.world.house import stream

from .dining import duplicate
from .housework import INLET, RICE, TV_W, WASHER
from .layout import BALCONY, CLEAN, DAY, EAT, IDLE, KITCHEN, LIVING, PREP, TV, edges, rises
from .life import check_life


def delayed_plates(life):
    """A diner may wait in the lounge. Preserve all commitments, including the person clearing up."""
    rng = stream(life.case.seed, "dinner-wait")
    m = life.members
    held = 0
    affected = 0
    propensity = rng.beta(1.3, 6.0, m)
    for i, acts in enumerate(life.task[:m]):
        living = life.zone[i] == LIVING
        for t, z in zip(*edges(acts == EAT), strict=True):
            if t % DAY < 990 or z >= life.n or not living[t:z].all():
                continue
            if acts[z] == CLEAN:
                continue
            # A ringing doorbell or an interrupted cook makes delays more likely.
            delayed = life.flags["bell"][max(0, t - 45) : t].any()
            if rng.random() > propensity[i] + 0.26 * delayed:
                continue
            wait = int(np.clip(round(rng.lognormal(3.13, 0.7)), 4, 85))
            end = z + wait
            if end >= life.n or not living[z:end].all() or not np.isin(acts[z:end], (IDLE, TV)).all():
                continue
            acts[t : t + wait] = IDLE
            acts[t + wait : end] = EAT
            held += wait
            affected += 1
    return dict(portions=affected, wait_min=held)


def courses(d, plans):
    """Plans reserve an operator. Actual phase lengths and keep-warm times need not match the plan."""
    rng = stream(d.life.case.seed, "course-lengths")
    prior = d[RICE]
    n = len(prior)
    out = np.zeros_like(prior)
    reuse = rng.beta(1.1, 5.1)
    quick = rng.uniform(0.8, 1.12)
    previous = -DAY
    skipped = 0
    for j, (person, start, ready, table) in enumerate(plans):
        if d.life.task[person, start] != PREP or d.life.zone[person, start] != KITCHEN:
            raise ValueError("cannot load cooker")
        # On a later meal the resident can prepare a different dish without starting the cooker again.
        if start - previous < 11 * 60 and rng.random() < reuse:
            skipped += 1
            continue
        previous = start
        limit = plans[j + 1][1] - 1 if j + 1 < len(plans) else n
        length = ready - start
        speed = np.clip(quick * rng.lognormal(0, 0.22), 0.65, 1.67)
        actual = min(round(length * speed), limit - start)
        positions = np.arange(actual) * length // actual
        out[start : start + actual] = prior[start + positions]
        # The warming element works on its own. A delayed dinner cannot affect the time of loading.
        warm = int(np.clip(rng.lognormal(2.85, 0.91), 1, 176))
        end = min(limit, max(table, start + actual) + warm)
        out[start + actual : end] = 32
    if len(rises(out > 50)) + skipped != len(plans):
        raise ValueError("course accounting")
    return out, skipped


def lounge(d, life):
    """A household's background television habit can change for a stretch of days."""
    rng = stream(life.case.seed, "background-screen")
    tv = d[TV_W]
    required = (life.task[: life.members] == TV).any(axis=0)
    on = required.copy()
    baseline = rng.beta(1.35, 1.45)
    habit = baseline
    stay_on = int(rng.integers(6, 49))
    change_at = 0
    a, z = edges(tv > 0)
    for start, end in zip(a, z, strict=True):
        if start >= change_at:
            habit = np.clip(baseline + rng.normal(0, 0.22), 0, 1)
            change_at = start + DAY * int(rng.integers(6, 36))
        attention = np.flatnonzero(required[start:end])
        if len(attention):
            # Leave short excursions in the same program, including a viewer coming back.
            first = start if rng.random() < habit else start + attention[0]
            finish = min(end, start + attention[-1] + 1 + int(rng.exponential(stay_on)))
            on[first:finish] = True
        elif rng.random() < habit:
            on[start:end] = True
    if not (d.awake[rises(on), LIVING] > 0).all() or (required & ~on).any():
        raise ValueError("impossible screen use")
    return tv * on


def postpone(d):
    """A laundry visit can be sorting. A later loaded cycle still needs a separate visit."""
    rng = stream(d.life.case.seed, "sorting")
    power = d[WASHER].copy()
    flow = d[INLET].copy()
    patience = rng.beta(1.1, 3.25)
    last = -DAY
    sorted_only = 0
    for start, end in zip(*edges(power > 0), strict=True):
        if start - last < 2 * DAY and rng.random() < patience:
            power[start:end] = 0
            flow[start:end] = 0
            sorted_only += 1
        else:
            last = start
    return power, flow, sorted_only


def revise(d, plans):
    """Apply a paired timing perturbation to already planned activities, before physical simulation."""
    life = duplicate(d.life)
    log = delayed_plates(life)
    check_life(life)
    if not np.array_equal((life.task == EAT).sum(axis=1), (d.life.task == EAT).sum(axis=1)):
        raise ValueError("diner conservation")
    changed = life.task != d.life.task
    for tasks in (life.task, d.life.task):
        if not np.isin(tasks[changed], (IDLE, TV, EAT)).all():
            raise ValueError("changed commitment")
    if (life.zone[changed] != LIVING).any() or not np.array_equal(life.zone, d.life.zone):
        raise ValueError("moved diner")

    signals = d.signals.copy()
    heat = d.heat.copy()

    def apply(room, name, values, fraction):
        heat[:, room] += fraction * (values - d[name])
        signals[name] = values

    rice, log["skipped"] = courses(d, plans)
    tv = lounge(d, life)
    washer, water, log["sorting"] = postpone(d)
    apply(KITCHEN, RICE, rice, 0.7)
    apply(LIVING, TV_W, tv, 0.9)
    apply(LIVING, "living.audio.watts", d["living.audio.watts"] * (tv > 0), 0.9)
    apply(BALCONY, WASHER, washer, 0.23)
    signals[INLET] = water
    signals["home.water.flow"] = np.maximum(0, d["home.water.flow"] + (water - d[INLET]))
    if not np.allclose(signals["home.water.flow"] - d["home.water.flow"], water - d[INLET], atol=4e-6):
        raise ValueError("water accounting")
    return replace(d, life=life, heat=heat, signals=signals), log
