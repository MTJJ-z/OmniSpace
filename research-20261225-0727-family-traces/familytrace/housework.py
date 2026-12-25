"""Alternative household routines on the existing minute calendar. No survey table is an input."""

from dataclasses import replace

import numpy as np
from homelearn.world.house import stream

from .bathing import water_patterns
from .devices import WASH_PROGRAM, _presence, machine
from .dining import duplicate
from .handover import by_person
from .layout import (
    BALCONY,
    CLEAN,
    DAY,
    EAT,
    IDLE,
    KITCHEN,
    LAUNDRY,
    LIVING,
    MOVING,
    PREP,
    ROOMS,
    SHOWER,
    SLEEP,
    TV,
    WALK,
    edges,
    past,
    rises,
)
from .life import check_life

RICE = "kitchen.rice.watts"
TV_W = "living.tv.watts"
FRIDGE = "kitchen.fridge.open"
WASHER = "balcony.washer.watts"
INLET = "balcony.washer.flow"


def flexible(life):
    """Leave both edges of a visit in the living room, next to either kitchen or balcony."""
    task = life.task[: life.members]
    return (life.zone[: life.members] == LIVING) & ((task == IDLE) | (task == TV))


def visit(life, free, lo, hi, length, room, activity, rng):
    """Reserve a visit starting in [lo, hi) or decline. The actual path must still fit."""
    left, right = max(0, lo - 1), min(life.n, hi + length)
    if right - left < length + 2:
        return None
    slots = np.lib.stride_tricks.sliding_window_view(free[:, left:right], length + 2, axis=1)
    i, t = np.nonzero(slots.all(axis=2))
    if not len(i):
        return None
    j = rng.integers(len(i))
    actor, at = int(i[j]), int(t[j] + left + 1)
    free[actor, at - 1 : at + length + 1] = False
    life.zone[actor, at : at + length] = room
    life.task[actor, at : at + length] = activity
    return actor, at


def rice_programs(life, free, servings):
    """Start just before a planned meal when an operator can load the cooker in time."""
    rng = stream(life.case.seed, "rice-calendar")
    power = np.zeros(life.n, np.int16)
    tasks = life.task[: life.members]
    cooked = tasks == EAT
    for m in servings:
        cooked[m.member, m.table : m.end] = False
    # Existing cooked meal starts can overlap another person's meal.
    starts = rises(cooked.any(axis=0))
    simple = {m.table for m in servings if m.kind == "simple"}
    dishes = sorted(set(map(int, starts)) | simple)
    pref = rng.beta(4.5, 1.9)
    stop = 0
    plans = []
    for t in dishes:
        if t < stop + 19 or t <= 50:
            continue
        morning = t % DAY < 615
        chance = pref * (0.54 if morning else 1.11) * (0.38 if t in simple else 1)
        if rng.random() >= chance:
            continue
        speed = rng.uniform(0.77, 1.24)
        sizes = [round(x * speed) for x in ((9, 7, 4) if rng.random() < 0.32 else (16, 11, 7))]
        length = sum(sizes)
        latest = t - length
        lo = max(1, stop + 1, latest - 28)
        if latest < lo:
            continue
        # Regular food preparation already in progress, otherwise reserve a short set-up trip.
        actor, beg = np.nonzero(tasks[:, lo : latest + 1] == PREP)
        if len(beg):
            j = int(beg.argmax())
            i, a = int(actor[j]), int(lo + beg[j])
        else:
            setup = visit(life, free, lo, latest + 1, 3, KITCHEN, PREP, rng)
            if setup is None:
                continue
            i, a = setup
        at = a
        for dwell, load in zip(sizes, (650, 310, 80), strict=True):
            power[at : at + dwell] = round(load * rng.uniform(0.86, 1.14))
            at += dwell
        stop = min(life.n, t + int(rng.integers(0, 22)))
        power[at:stop] = 32
        plans.append((i, a, at, t))
    for i, a, b, t in plans:
        if not (
            life.zone[i, a] == KITCHEN
            and life.task[i, a] == PREP
            and a < b <= t
            and (tasks[:, t] == EAT).any()
        ):
            raise ValueError("rice without an operator or serving")
    if len(rises(power > 50)) != len(plans):
        raise ValueError("overlapping dishes")
    return power, plans


def laundry(life, free, base):
    """Fixed existing loads plus a basket refilled by clothing changes and towels."""
    rng = stream(life.case.seed, "basket")
    task = life.task[: life.members]
    existing = rises(base[WASHER] > 0)
    # An index on past items, not on the number of people coming home later in the day.
    items = np.zeros(life.n)
    for person in task:
        a = rises(person == SHOWER)
        items[a] += rng.uniform(0.46, 1.2)
        ends = np.flatnonzero((person[:-1] == SLEEP) & (person[1:] != SLEEP)) + 1
        ends = ends[(ends % DAY >= 240) & (ends % DAY <= 750)]
        items[ends] += rng.uniform(0.70, 1.1)
    totals = np.r_[0.0, np.cumsum(items)]
    capacity = rng.uniform(5.0, 10.5)
    patience = rng.uniform(0.35, 0.93)
    basket = rng.uniform(0, capacity)
    extra = []
    checkpoints = np.array(
        [
            day * DAY + int(rng.integers(lo, hi))
            for day in range(life.case.days)
            for lo, hi in [(508, 690), (980, 1305)]
        ]
    )
    occupied = np.zeros(life.n, bool)
    occupied[existing] = True
    prev = 0
    busy = 0
    for t in np.union1d(existing, checkpoints):
        basket += totals[t] - totals[prev]
        prev = t
        if occupied[t]:
            basket = max(0.0, basket - capacity)
            continue
        # Reserve time for the longest extra program, including the setup search window.
        if t < busy or base[WASHER][t : t + 185].any() or t + 185 >= life.n:
            continue
        if basket < capacity or rng.random() > patience:
            continue
        slot = visit(life, free, t, t + 48, 6, BALCONY, LAUNDRY, rng)
        if slot is not None:
            i, a = slot
            extra.append(a)
            busy = a + 140
            basket -= capacity
    more, flow = machine(life.n, extra, rng, WASH_PROGRAM, True)
    if len(rises(more > 0)) != len(extra) or np.any((more > 0) & (base[WASHER] > 0)):
        raise ValueError("washer unavailable")
    if len(extra) and not np.all((task[:, extra] == LAUNDRY).any(axis=0)):
        raise ValueError("unattended loading")
    return more, flow


def drinks(life, free, prior):
    rng = stream(life.case.seed, "small-errands")
    fridge = prior.copy()
    days = life.case.days
    snack = rng.uniform(0.19, 0.68)
    for day in range(days):
        for lo, hi in ((490, 600), (819, 1000), (1150, 1350)):
            if rng.random() > snack:
                continue
            a = visit(
                life, free, day * DAY + lo, day * DAY + hi, int(rng.integers(1, 4)), KITCHEN, WALK, rng
            )
            if a is not None:
                fridge[a[1]] = True
    storing = rises((life.task[: life.members] == CLEAN).any(axis=0))
    fridge[storing[rng.random(len(storing)) < 0.37]] = True
    if (fridge & ~prior & ~(life.zone == KITCHEN).any(axis=0)).any():
        raise ValueError("fridge used from another room")
    return fridge


def television(life, awake):
    """Programs can outlast the last viewer. Never start an extra show in an empty room."""
    rng = stream(life.case.seed, "communal-screen")
    watching = (life.task[: life.members] == TV).any(axis=0)
    active = awake[:, LIVING] > 0
    meal = (life.task[: life.members] == EAT).any(axis=0) & active
    habit = rng.beta(3.6, 1.75)
    quiet = (
        active
        & ~watching
        & ((life.task[: life.members] == IDLE) & (life.zone[: life.members] == LIVING)).any(axis=0)
    )
    on = watching.copy()
    a, z = edges(active)
    until = np.zeros(life.n, int)
    until[a] = z
    np.maximum.accumulate(until, out=until)
    for t in rises(meal):
        evening = t % DAY >= 995
        if rng.random() < habit * (1 if evening else 0.34):
            run = int(rng.integers(54, 165) if evening else rng.integers(14, 65))
            on[t : min(t + run, until[t] + rng.integers(5, 52))] = True
    for day in range(life.case.days):
        for lo, hi, rate in ((400, 605, 0.32), (1090, 1335, 0.73)):
            if rng.random() > rate * habit:
                continue
            left = day * DAY + lo
            options = np.flatnonzero(quiet[left : day * DAY + hi])
            if len(options):
                t = left + int(rng.choice(options))
                run = int(rng.integers(35, 144))
                on[t : min(t + run, until[t] + rng.integers(4, 39))] = True
    for t in edges(on)[1]:
        length = rng.integers(4, 39) if rng.random() < habit else 0
        on[t : t + length] = True
    if not active[rises(on)].all():
        raise ValueError("TV started with nobody awake")
    return on


def alerts(life):
    """Some couriers ring early, some calls go unanswered. Do not move any door openings."""
    rng = stream(life.case.seed, "ring-lead")
    bell = life.flags["bell"].copy()
    delay = rng.uniform(0.4, 2.2)
    propensity = rng.uniform(0.015, 0.18)
    for t in rises(life.flags["bell"]):
        if not life.flags["pickup"][t + 1 : t + 4].any():
            continue
        before = max(0, t - min(10, int(rng.exponential(delay))))
        if (
            before < t
            and not bell[max(0, before - 1) : t].any()
            and not life.flags["arrival"][before:t].any()
        ):
            bell[t] = False
            bell[before] = True
    for day in range(life.case.days):
        if rng.random() < propensity:
            t = day * DAY + int(rng.integers(515, 1245))
            if not bell[t - 10 : t + 11].any():
                bell[t] = True
    life.flags["bell"] = bell
    return bell


def routines(d, servings):
    """Rebuild affected sensors and end-use heat, keep the same home and sleep schedule."""
    src = d.life
    life = duplicate(src)
    free = flexible(life)
    signals = d.signals.copy()
    rice, plans = rice_programs(life, free, servings)
    extra, flow = laundry(life, free, d)
    signals[FRIDGE] = drinks(life, free, d[FRIDGE])
    signals["entry.bell.ring"] = alerts(life)
    check_life(life)
    changed = (src.task != life.task) | (src.zone != life.zone)
    if np.any(changed[: life.members] & ~flexible(src)) or changed[life.members :].any():
        raise ValueError("moved commitment")
    occ, active, awake, cross, bed = _presence(life.zone, life.task, MOVING)
    residual = d.active - _presence(src.zone, src.task, MOVING)[1]
    active += residual
    if (active > occ).any() or not np.array_equal(bed, d["bedroom.bed.occupied"]):
        raise ValueError("presence accounting")
    light = d.light.copy()
    heat = d.heat.copy()

    def update(room, key, watts, fraction):
        new = np.asarray(watts, np.int16)
        heat[:, room] += fraction * (new - d[key])
        signals[key] = new

    update(KITCHEN, RICE, rice, 0.70)
    update(BALCONY, WASHER, d[WASHER] + extra, 0.23)
    signals[INLET] = d[INLET] + flow
    signals["home.water.flow"] = d["home.water.flow"] + flow
    on = television(life, awake)
    update(LIVING, TV_W, on * (int(d[TV_W].max()) or 103), 0.90)
    update(LIVING, "living.audio.watts", on * 26, 0.90)
    for room in (KITCHEN, BALCONY):
        key = ROOMS[room] + ".light"
        light[:, room] |= past(
            (awake[:, room] > 0) & (d.awake[:, room] == 0) & (d.exterior[:, 2] < 90), 3
        )
        signals[key + ".on"] = light[:, room]
        update(room, key + ".watts", light[:, room] * max(6, int(d[key + ".watts"].max())), 0.9)
    enriched = replace(
        d,
        life=life,
        signals=signals,
        occupied=occ,
        active=active,
        awake=awake,
        crossing=cross,
        heat=heat,
        light=light,
    )
    result = water_patterns(enriched, by_person(life))["fixture"]
    return result, plans
