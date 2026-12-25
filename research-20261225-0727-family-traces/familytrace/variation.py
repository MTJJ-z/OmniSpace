"""Independent, removable perturbations of cooking, sleep schedules and household HVAC use."""

from dataclasses import replace

import numpy as np
from homelearn.world.house import stream

from .building import CO2, DOORS, DRIVERS, VAPOUR, Building, _simulate, dwelling, electric, initial_state
from .chains import STOVE
from .comfort import AT, COLD, CONTEXT, DURATION, HOT, opportunities
from .dining import MOVABLE, duplicate
from .layout import DAY, KITCHEN, LIVING, OUT, REST, SLEEP, WALK, edges
from .life import check_life


def stove(d):
    """Let the same handoff interrupt heat in different ways. Let ordinary recipes also change heat."""
    life = d.life
    rng = stream(life.case.seed, "cooking-variability")
    power = d[STOVE].copy()
    hold = life.flags["simmer"]
    propensity = rng.dirichlet([1.1, 3.8, 1.4])
    for a, z in zip(*edges(hold), strict=True):
        before = power[max(0, a - 1)]
        reaction = rng.choice(3, p=propensity)
        if reaction == 0:
            power[a:z] = before
        elif reaction == 1:
            power[a:z] = int(before * rng.uniform(0.12, 0.52))
        else:
            power[a:z] = 0
    pattern = rng.uniform(0.28, 0.97)
    for a, z in zip(*edges((d[STOVE] > 0) & ~hold), strict=True):
        if z - a < 10 or rng.random() >= pattern:
            continue
        lo = a + int(rng.integers(3, z - a - 3))
        hi = min(z, lo + max(2, round(rng.lognormal(1.8, 0.55))))
        power[lo:hi] = (power[lo:hi] * rng.uniform(0.13, 0.68)).astype(np.int16)
    # Keep hood run-on unchanged. Electrical, sensible and particle sources all see the new hob state.
    heat = d.heat.copy()
    heat[:, KITCHEN] += 0.48 * (power - d[STOVE])
    return replace(d, signals=d.signals | {STOVE: power}, heat=heat)


def weekly(src):
    """Alter pre-sleep or post-wake leisure when tomorrow is free. Leave travel and appointments intact."""
    life = duplicate(src)
    rest = ~life.calendar["workday"][::144]
    family = stream(life.case.seed, "weekly-household").normal(0, 53)
    for i, bed in enumerate(life.assigned):
        rng = stream(life.case.seed, f"weekly-{i}")
        delay = family + rng.normal(0, 39)
        task = life.task[i]
        room = life.zone[i]
        available = np.isin(task, (*MOVABLE, REST))
        for a, z in zip(*edges(task == SLEEP), strict=True):
            if z - a < 300 or a < DAY or z >= life.n - 145 or not rest[z // DAY]:
                continue
            shift = int(np.clip(round(delay + rng.normal(0, 14)), -103, 120))
            if shift > 0:
                # A late sleeper can stay up in bed. Morning washing or work may still force an early wake.
                t = a + min(shift, max(0, z - a - 285))
                task[a:t] = REST
                extension = min(85, round(shift * 0.69))
                u = z
                while u < z + extension and available[u]:
                    u += 1
                if u - z >= 3:
                    room[z : u - 1] = bed
                    task[z : u - 1] = SLEEP
                    room[u - 1] = LIVING
                    task[u - 1] = WALK
            else:
                # Move bedtime only through uncommitted slots. Preserve a path back from the original room.
                t = a
                while t > a + shift and available[t - 1]:
                    t -= 1
                if a - t >= 4:
                    room[t] = LIVING
                    task[t] = WALK
                    room[t + 1 : a] = bed
                    task[t + 1] = REST
                    task[t + 2 : a] = SLEEP
                earlier = min(max(0, z - a - 285), round(-shift * 0.65))
                task[z - earlier : z] = REST
    check_life(life)
    if not np.array_equal(life.zone == OUT, src.zone == OUT):
        raise ValueError("changed absence")
    return life


def choices(life, degree=1.0):
    """A shared attitude to comfort and expense, with member-level preferences from the baseline."""
    events = opportunities(life)
    rng = stream(life.case.seed, "shared-ac-use")
    propensity = rng.normal() + 1.6 * (0.5 - life.profile.economy)
    tier = float(np.tanh(propensity * 0.85))
    if not degree or not len(events):
        return events
    # Deeply frugal households accept a wider temperature band. In cold weather
    # the same house can prefer personal warmth over switching on room heating.
    position = degree * tier
    penalty = max(0.0, -position) ** 3
    regular = max(0.0, position) ** 3
    events[:, HOT] += 4.6 * penalty - 3.1 * regular
    events[:, COLD] -= 2.55 + 3.2 * penalty - 1.8 * regular
    events[:, CONTEXT] += 2.15 * position - 2.5 * penalty
    if rng.random() > 0.71 + 0.18 * position:
        events[:, COLD] = -40
    t = events[:, AT].astype(int)
    evening = (t % DAY >= 1130) | (t % DAY < 150)
    length = events[:, DURATION] * (1 + 0.40 * position - 0.38 * penalty)
    extend = (rng.random(len(events)) < regular) & evening
    length = np.where(extend, np.maximum(length, rng.integers(440, 720, len(events))), length)
    events[:, DURATION] = np.rint(np.clip(length, 18, 750))
    return events


def integrate(data, requests):
    """Keep the exact frozen integrator. Only the intention stream is exchanged."""
    b = dwelling(data)
    history, out = _simulate(
        data.exterior,
        data.occupied,
        data.awake,
        data.life.zone,
        data.life.task,
        data.window,
        data.heat,
        np.column_stack([data[k] for k in DRIVERS]).astype(np.float32),
        requests,
        b.area,
        b.airflow,
        b.conductance,
        b.glazing,
        b.shell,
        b.tank,
        b.fridge,
        b.aspect,
        DOORS,
        data.life.members,
        initial_state(data.exterior),
    )
    if (
        not np.isfinite(history).all()
        or not np.isfinite(out).all()
        or np.any(history[:, :, VAPOUR : CO2 + 1] < 0)
    ):
        raise ValueError("unstable state")
    return Building(data, history, out, electric(data, out))
