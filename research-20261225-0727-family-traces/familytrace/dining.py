"""Supplement missed meals without rescheduling fixed commitments or treating every meal as cooking."""

from dataclasses import dataclass, replace

import numpy as np
from homelearn.world.house import stream

from .devices import _presence
from .layout import (
    DAY,
    DESK,
    EAT,
    ENTRY,
    FETCH,
    GAME,
    IDLE,
    KITCHEN,
    LIVING,
    MOVING,
    OUT,
    STUDY,
    TV,
    WALK,
    Life,
    edges,
    past,
    rises,
)
from .life import check_life

SLOTS = ((300, 625, 458), (625, 969, 748), (969, 1440, 1121))
MOVABLE = (IDLE, TV, DESK, GAME)


@dataclass(frozen=True)
class Serving:
    member: int
    slot: int
    start: int
    table: int
    end: int
    kind: str
    cooked: int = -1
    bell: int = -1
    arrived: int = -1


def reserve(allow, lo, hi, target, length):
    """Prefer the nearest feasible minute inside a contiguous gap."""
    a, z = edges(allow[lo:hi])
    use = z - a >= length
    if not use.any():
        return None
    possible = np.clip(target, a[use] + lo, z[use] + lo - length)
    return int(possible[np.argmin(abs(possible - target))])


def duplicate(life: Life):
    return replace(
        life,
        zone=life.zone.copy(),
        task=life.task.copy(),
        flags={k: v.copy() for k, v in life.flags.items()},
    )


def serve(src):
    life = duplicate(src)
    m = life.members
    rng = stream(life.case.seed, "dining-v1")
    clock = rng.normal(0, 29, (m, 3))
    appetite = rng.beta([4, 12, 18], [1.45, 1, 1], (m, 3))
    preference = rng.beta(1.45, 5.5)
    reheating = has_microwave(life)
    # Surplus belongs to a finished cooked meal. Remove servings as they are used.
    cooked = rises((life.task[:m] == EAT).any(axis=0))
    spare = rng.binomial(min(4, m + 1), rng.uniform(0.15, 0.61), len(cooked))
    free = np.isin(life.task[:m], MOVABLE) & np.isin(life.zone[:m], [LIVING, STUDY])
    new = []
    heat_busy = np.zeros(life.n, bool)
    pickup_busy = (
        life.flags["pickup"].copy() | life.flags["arrival"] | life.flags["departure"] | life.flags["bell"]
    )
    last_order = -2 * DAY
    for day in range(life.case.days):
        for k, (left, right, peak) in enumerate(SLOTS):
            lo, hi = day * DAY + left, day * DAY + right
            wants = []
            for i in range(m):
                if np.any(life.task[i, lo:hi] == EAT) or rng.random() > appetite[i, k]:
                    continue
                if not free[i, lo:hi].any():
                    continue
                target = min(hi - 1, max(lo, day * DAY + round(peak + clock[i, k] + rng.normal(0, 27))))
                # A return well after dinner may mean a meal elsewhere.
                if life.zone[i, target] == OUT and rng.random() < (0.69 if k < 2 else 0.52):
                    continue
                duration = int(rng.integers(9, 24)) if k == 0 else int(rng.integers(15, 39))
                prep = int(rng.integers(3, 10))
                a = reserve(free[i], lo, hi, target, duration + prep + 2)
                if a is not None:
                    wants.append((a, i, duration, prep))
            for a, i, duration, prep in sorted(wants):
                # One minute at either end for crossing the living room and rejoining the original path.
                t = a + 1
                eat = t + prep
                end = eat + duration
                chosen = -1
                bell = -1
                arrival = -1
                options = np.flatnonzero((cooked < t) & (cooked >= t - 26 * 60) & (spare > 0))
                handoff = (
                    k > 0
                    and t - last_order > 140
                    and rng.random() < preference
                    and not pickup_busy[max(0, t - 12) : t + 13].any()
                )
                if handoff:
                    kind = "delivery"
                    last_order = t
                    if rng.random() < 0.69:
                        bell = t - 1
                        life.flags["bell"][bell] = True
                    pickup_busy[t] = True
                    life.flags["pickup"][t] = True
                    life.zone[i, t : t + 2] = ENTRY
                    life.task[i, t : t + 2] = FETCH
                    life.zone[i, t + 2 : eat] = LIVING
                    life.task[i, t + 2 : eat] = IDLE
                else:
                    if len(options) and rng.random() < (0.38 if k == 0 else 0.72):
                        j = options[-1]
                        spare[j] -= 1
                        chosen = int(cooked[j])
                        if reheating and not heat_busy[t:eat].any() and rng.random() < 0.85:
                            kind = "reheat"
                            heat_busy[t:eat] = True
                        else:
                            kind = "saved"
                    else:
                        kind = "simple"
                    life.zone[i, t:eat] = KITCHEN
                    life.task[i, t:eat] = IDLE
                if k == 2:
                    prev = np.flatnonzero(life.flags["arrival"][max(lo, t - 100) : t])
                    if len(prev):
                        out = life.zone[i, max(lo, t - 100) : t] == OUT
                        if out.any():
                            arrival = int(max(lo, t - 100) + np.flatnonzero(out)[-1] + 1)
                life.zone[i, a] = LIVING
                life.task[i, a] = WALK
                life.zone[i, eat:end] = LIVING
                life.task[i, eat:end] = EAT
                life.task[i, end] = WALK
                new.append(Serving(i, k, t, eat, end, kind, chosen, bell, arrival))
    check_life(life)
    if not np.array_equal(life.zone == OUT, src.zone == OUT):
        raise ValueError("changed visit")
    if not np.array_equal(life.task[~np.isin(src.task, MOVABLE)], src.task[~np.isin(src.task, MOVABLE)]):
        raise ValueError("changed protected task")
    return life, new


def has_microwave(life):
    return stream(life.case.seed, "dining-oven").random() < 0.8


def prepare(base, life, servings):
    # Preserve draws for every unrelated appliance. Adding one fridge opening must not
    # redraw the year's washing machine programs, shower flow, or router history.
    occupants, active, awake, crossing, bed = _presence(life.zone, life.task, MOVING)
    updates = base.signals.copy()
    for key in ("kitchen.fridge.open", "kitchen.tap.flow", "home.water.flow"):
        updates[key] = updates[key].copy()
    updates["bedroom.bed.occupied"] = bed
    updates["study.desk.occupied"] = ((life.task == DESK) | (life.task == GAME)).any(axis=0)
    pickup = life.flags["pickup"] & ~base.life.flags["pickup"]
    updates["entry.bell.ring"] = life.flags["bell"]
    updates["entry.contact.open"] = base["entry.contact.open"] | pickup
    updates["entry.lock.locked"] = base["entry.lock.locked"] & ~past(pickup, 3)
    d = replace(
        base,
        life=life,
        signals=updates,
        heat=base.heat.copy(),
        light=base.light.copy(),
        occupied=occupants,
        awake=awake,
        active=active,
        crossing=crossing,
    )
    microwave = np.zeros(life.n, np.int16)
    rng = stream(life.case.seed, "quick-meal-device")
    for item in servings:
        if item.kind == "delivery":
            continue
        t = item.start
        stop = item.table
        if item.kind in ("saved", "reheat") or rng.random() < 0.57:
            d.signals["kitchen.fridge.open"][t] = True
        # Entry already counted as movement. Subsequent handling precedes the meal.
        d.active[t + 1 : stop, KITCHEN] += 1
        if item.kind == "reheat":
            microwave[t + 1 : stop] = int(rng.integers(775, 1220))
        if rng.random() < 0.69:
            water = rng.uniform(0.2, 1.25)
            d.signals["kitchen.tap.flow"][t] += water
            d.signals["home.water.flow"][t] += water
    if has_microwave(life):
        d.signals["kitchen.microwave.watts"] = microwave
        d.heat[:, KITCHEN] += microwave * 0.58
    for room, name in ((KITCHEN, "kitchen"), (ENTRY, "entry")):
        newly = (d.awake[:, room] > 0) & (base.awake[:, room] == 0) & (d.exterior[:, 2] < 90)
        light = past(newly, 2) & ~base.light[:, room]
        d.light[light, room] = True
        key = name + ".light.watts"
        watts = int(base[key].max())
        d.signals[key] = d.light[:, room].astype(np.int16) * watts
        d.signals[name + ".light.on"] = d.light[:, room]
        d.heat[light, room] += 0.9 * watts
    if (d.active > d.occupied).any() or (d.active[:, KITCHEN] > d.awake[:, KITCHEN]).any():
        raise ValueError("overcounted movement")
    return d
