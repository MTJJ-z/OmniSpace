"""Place household tasks on an unbroken minute clock, then walk each path on the dwelling graph."""

import numpy as np
from homelearn.world.calendar import calendar, lagged
from homelearn.world.house import sample_profile, stream
from numba import njit
from realism.climate import climate

from .layout import (
    AWAY,
    BALCONY,
    BATH,
    BED,
    CHANGE,
    CLEAN,
    COOK,
    DAY,
    DESK,
    EAT,
    ENTRY,
    FETCH,
    GAME,
    IDLE,
    KITCHEN,
    LAUNDRY,
    LIVING,
    NEXT,
    OUT,
    PREP,
    REST,
    SECOND,
    SHOWER,
    SLEEP,
    STUDY,
    TV,
    WALK,
    WASH,
    Case,
    Life,
    rises,
)


@njit(cache=True)
def _walk(zone, task, paths):
    for i in range(len(zone)):
        for t in range(1, zone.shape[1]):
            dst = zone[i, t]
            origin = zone[i, t - 1]
            if dst != origin:
                hop = paths[origin, dst]
                if hop != dst:
                    zone[i, t] = hop
                    task[i, t] = WALK


def _member_days(p, c, rng, days, i):
    # The two buffer days let late night routines finish on their own clock.
    d = np.arange(-1, days + 1)
    idx = d.clip(0, days - 1)
    rest = ~c["workday"][::144][idx]
    trip = c["trip"][::144][idx]
    student = i >= 2 and rng.random() < 0.67
    late = i == 0 and p.schedule == "late"
    chronotype = 43 * late - 36 * student + rng.normal(0, 39)
    weekly = rng.normal(22, 26)
    remote = c["remote"][::144][idx] if i == 0 else rng.random(len(d)) < rng.beta(1.4, 5)
    onsite = ~rest & ~remote
    wake = d * DAY + np.clip(
        np.rint(417 + chronotype * 0.72 + weekly * rest + rng.normal(0, 19, len(d))), 297, 650
    ).astype(int)
    sleep = d * DAY + np.clip(
        np.rint(
            1433 + chronotype - 55 * student + weekly * np.roll(rest, -1) + rng.normal(0, 25, len(d))
        ),
        1225,
        1575,
    ).astype(int)
    drift = lagged(rng.normal(0, 80, len(d)), 0.68, 0)
    overtime = lagged(rng.random(len(d)) < 0.1, 0.48, 0) > 0.4
    back = d * DAY + np.clip(
        np.rint(1080 + late * 62 - 58 * student + drift + overtime * 124 + rng.normal(0, 28, len(d))),
        905,
        1390,
    ).astype(int)
    excursion = ~onsite & (rng.random(len(d)) < 0.50)
    leave = wake + rng.integers(32, 83, len(d)) + excursion * rng.integers(70, 321, len(d))
    back -= excursion * rng.integers(0, 141, len(d))
    sleep = np.maximum(sleep, back + 57)
    return wake, sleep, onsite | excursion, leave, back, trip, remote & ~rest


def _reserve(busy, request, end, length):
    """A single bathroom. Include margin for changing occupants, allow abandonment."""
    t = request
    while t + length <= min(end, len(busy)):
        taken = np.flatnonzero(busy[t : t + length])
        if not len(taken):
            busy[t : t + length + 2] = True
            return t
        t += int(taken[-1]) + 1
    return None


def lives(case: Case) -> Life:
    seed, days = case.seed, case.days
    p = sample_profile(case.key, seed, days)
    c = calendar(p, seed, days, False)
    climate(c, p, seed)
    m = p.home.people
    n = days * DAY
    # Include a padding day at each end. Task assignments are always absolute, never modulo a day.
    span = n + 2 * DAY
    rng = stream(seed, "family-calendar")
    beds = np.array(
        [BED if i == 0 or (i == 1 and rng.random() < 0.83) else SECOND for i in range(m)], dtype=np.int8
    )
    schedules = [_member_days(p, c, stream(seed, f"person-{i}"), days, i) for i in range(m)]
    zone = np.full((m + 2, span), LIVING, np.int8)
    task = np.full_like(zone, IDLE)
    zone[m:] = OUT
    task[m:] = AWAY
    doorbell = np.zeros(span, bool)
    pause = np.zeros(span, bool)
    reserved = np.zeros(span, bool)
    waiting = np.zeros(span, np.int16)
    trip = np.zeros(span, bool)
    exercise = np.zeros(span, bool)
    cook_weights = rng.dirichlet([2.6 if i < 2 else 0.45 for i in range(m)])
    if m > 2:
        cook_weights[2:] *= 0.28
    cook_rate = rng.uniform(0.47, 0.98)
    short_visit = rng.beta(2.2, 2.2, m)
    evening_shower = rng.beta(3.6, 1.8, m)
    screen = rng.uniform(0.38, 0.9, m)
    guest_prob = p.guests * 0.80
    door_rate = rng.uniform(0.045, 0.27)

    def put(i, a, b, location, activity):
        if b <= a:
            return
        zone[i, a:b] = location
        task[i, a:b] = activity

    for i, (wake, sleep, out, leave, back, away, remote) in enumerate(schedules):
        wake = wake + DAY
        sleep = sleep + DAY
        for j in range(days + 1):
            start, end = int(wake[j]), int(sleep[j])
            if away[j]:
                # Multi-day absence starts on departure, not at 00:00.
                if not j or not away[j - 1]:
                    put(i, start, int(leave[j] + DAY), LIVING, IDLE)
                a = int(leave[j] + DAY) if not j or not away[j - 1] else start
                put(i, a, int(wake[j + 1]), OUT, AWAY)
                if i == 0:
                    trip[a : wake[j + 1]] = True
                continue
            returning = j > 0 and away[j - 1]
            if returning or out[j]:
                put(i, start if returning else int(leave[j] + DAY), int(back[j] + DAY), OUT, AWAY)
                home = int(back[j] + DAY)
                if returning and i == 0:
                    trip[start:home] = True
                if i == 0 and rng.random() < 0.21:
                    exercise[home : home + 55] = True
            else:
                home = j * DAY + 1010
                for a, b in [(552, 710), (810, 990)]:
                    if remote[j] or rng.random() < 0.19:
                        put(i, j * DAY + a, j * DAY + b, STUDY, DESK)
                if rng.random() < 0.29:
                    a = j * DAY + int(rng.integers(735, 832))
                    put(i, a, a + int(rng.integers(18, 61)), beds[i], SLEEP)
            if not returning:
                a = start + int(rng.integers(4, 19))
                t = _reserve(reserved, a, min(a + 34, leave[j] + DAY), 6)
                if t is not None:
                    put(i, t, t + 6, BATH, WASH)
            # Evening TV and gaming can continue past midnight.
            quiet = end - int(rng.integers(4, 45))
            start_screen = max(home + 8, j * DAY + int(rng.integers(1110, 1260)))
            if rng.random() < screen[i]:
                game = rng.random() < 0.31
                stop = min(quiet, start_screen + int(rng.integers(36, 357)))
                put(i, start_screen, stop, STUDY if game else LIVING, GAME if game else TV)
            if rng.random() < short_visit[i]:
                a = home + int(rng.integers(3, 19))
                put(i, a, min(quiet, a + int(rng.integers(5, 39))), beds[i], CHANGE)
            put(i, quiet, end, beds[i], REST)
            put(i, end, int(wake[j + 1]), beds[i], SLEEP)

    # Assign cooking to an available resident. Meals, clean-up and unplanned interruptions share one clock.
    for j in range(days + 1):
        base = j * DAY

        def available(a, b):
            return np.flatnonzero(~np.isin(task[:m, a:b], [AWAY, SLEEP, WASH, REST]).any(axis=1))

        for k in range(3):
            start = base + int(rng.integers(*[(420, 534), (660, 748), (1025, 1170)][k]))
            length = int(rng.integers(*[(9, 23), (17, 41), (23, 55)][k]))
            prep = int(rng.integers(5, 17))
            eat = start + prep + length
            end = eat + int(rng.integers(16, 36))
            people = available(start, end + 12)
            if not len(people) or rng.random() > cook_rate * [0.63, 0.74, 1][k]:
                continue
            owner = int(rng.choice(people, p=cook_weights[people] / cook_weights[people].sum()))
            put(owner, start, start + prep, KITCHEN, PREP)
            put(owner, start + prep, eat, KITCHEN, COOK)
            for i in people:
                if i == owner or rng.random() < 0.81:
                    put(i, eat, end, LIVING, EAT)
            cleaner = int(rng.choice(people))
            put(cleaner, end, end + int(rng.integers(6, 13)), KITCHEN, CLEAN)
            if k == 2 and rng.random() < door_rate:
                ring = start + prep + int(rng.integers(6, length - 8))
                who = owner if rng.random() < 0.61 else int(rng.choice(people))
                doorbell[ring] = True
                stop = ring + int(rng.integers(4, 7))
                put(who, ring + 1, stop, ENTRY, FETCH)
                if who == owner:
                    pause[ring + 1 : stop + 1] = True
        # Deliveries outside cooking hours are necessary negative controls.
        if rng.random() < 0.14:
            ring = base + int(rng.integers(575, 1291))
            valid = np.flatnonzero(np.isin(task[:m, ring : ring + 7], [IDLE, TV, DESK, GAME]).all(axis=1))
            if len(valid):
                doorbell[ring] = True
                put(int(rng.choice(valid)), ring + 1, ring + 6, ENTRY, FETCH)
        if rng.random() < guest_prob:
            a = base + int(rng.integers(620, 1220))
            b = a + int(rng.integers(35, 211))
            if ((zone[:m, a - 4 : b + 5] != OUT).all(axis=1)).any():
                for guest in range(m, m + int(rng.integers(1, 3))):
                    put(guest, a, b, LIVING, IDLE)
                doorbell[a - 1] = True
        if rng.random() < min(0.83, 0.21 + 0.095 * m):
            for t in base + rng.integers(495, 1340, 5):
                possible = np.flatnonzero(
                    np.isin(task[:m, t : t + 7], [IDLE, TV, DESK, GAME]).all(axis=1)
                )
                if len(possible):
                    put(int(rng.choice(possible)), t, t + 7, BALCONY, LAUNDRY)
                    break

        requests = []
        for i, (wake, sleep, out, leave, back, away, _remote) in enumerate(schedules):
            if away[j]:
                continue
            night = rng.random() < evening_shower[i]
            if not night and rng.random() < 0.55:
                continue
            if night:
                home = int(back[j] + DAY) if out[j] or (j > 0 and away[j - 1]) else base + 1010
                want = (
                    home + int(rng.integers(8, 53))
                    if rng.random() < 0.36
                    else int(sleep[j] + DAY - rng.integers(33, 157))
                )
                latest = int(sleep[j] + DAY)
                want = max(home + 3, want)
            else:
                want = int(wake[j] + DAY + 9)
                latest = int(leave[j] + DAY) if out[j] else want + 74
            duration = int(np.clip(np.rint(rng.lognormal(2.16, 0.43)), 4, 29)) + 2
            requests.append((want, i, min(want + 90, latest), duration))

        for want, i, latest, duration in sorted(requests):
            # Search for a common gap in the person's commitments and the shared bathroom.
            a = want
            while a + duration <= latest:
                blocked = np.flatnonzero(
                    ~np.isin(task[i, a : a + duration], [REST, IDLE, DESK, TV, GAME, CHANGE])
                )
                if len(blocked):
                    a += int(blocked[-1]) + 1
                    continue
                t = _reserve(reserved, a, a + duration, duration)
                if t is None:
                    a += 1
                    continue
                put(i, t, t + duration, BATH, SHOWER)
                waiting[t] = t - want
                if (
                    t + duration + 6 <= latest
                    and np.isin(task[i, t + duration : t + duration + 6], [TV, GAME, IDLE, REST]).all()
                ):
                    put(i, t + duration, t + duration + 6, beds[i], CHANGE)
                break

    _walk(zone, task, NEXT)
    section = slice(DAY, DAY + n)
    zone, task = zone[:, section].copy(), task[:, section].copy()
    home = zone != OUT
    arrivals = np.zeros(n, bool)
    departures = np.zeros(n, bool)
    arrivals[1:] = (home[:, 1:] & ~home[:, :-1]).any(axis=0)
    departures[1:] = (~home[:, 1:] & home[:, :-1]).any(axis=0)
    pickup = np.zeros(n, bool)
    for i in range(m):
        pickup[rises(task[i] == FETCH)] = True
    waits = np.zeros(n, np.int16)
    for t in rises((task == SHOWER).any(axis=0)):
        waits[t] = waiting[section][max(0, t - 3) : t + 1].max(initial=0)
    flags = dict(
        arrival=arrivals,
        departure=departures,
        pickup=pickup,
        bell=doorbell[section],
        simmer=pause[section],
        wait=waits,
        exercise=exercise[section],
        trip=trip[section],
    )
    return Life(case, p, zone, task, beds, c, flags)


def check_life(life: Life):
    loc, task = life.zone, life.task
    if not np.array_equal(NEXT[loc[:, :-1], loc[:, 1:]], loc[:, 1:]):
        raise ValueError("disconnected move")
    home = loc != OUT
    if (home[life.members :].any(axis=0) & ~home[: life.members].any(axis=0)).any():
        raise ValueError("unhosted guest")
    if (life.count(BATH) > 1).any():
        raise ValueError("bathroom conflict")
    for activity, room in [(COOK, KITCHEN), (SHOWER, BATH), (FETCH, ENTRY), (AWAY, OUT)]:
        if np.any((task == activity) & (loc != room)):
            raise ValueError("activity away from room")
    for i, room in enumerate(life.assigned):
        if np.any((task[i] == SLEEP) & (loc[i] != room)):
            raise ValueError("sleep location")
