"""Change P1's daily itinerary without changing the other residents' head count."""

import numpy as np
from homelearn.contracts import DAY
from homelearn.world.calendar import Context, calendar, days_on, lagged
from homelearn.world.house import Profile, stream
from scipy.special import expit

ROOMS = ("outside", "bedroom", "bath", "study", "kitchen", "entry", "balcony", "living")


def itinerary(p: Profile, seed: int, days: int) -> Context:
    c = calendar(p, seed, days, False)
    rng = stream(seed, "itinerary")
    d, t = c.day, c.slot
    index = np.arange(days)
    rest = ~c["workday"][::DAY]
    away = c["trip"][::DAY]
    onsite = ~(rest | away | c["remote"][::DAY])
    late = p.schedule == "late"
    original = c["p1"]
    other_residents = c["residents"] - (original != 0)
    for code, name in enumerate(ROOMS[1:], 1):
        c.rooms[name] -= original == code

    # Shared part of a run of late evenings, plus a possible longer schedule change.
    delay = lagged(rng.normal(0, 5.5, days), 0.73, 0)
    extra = days_on(rng, days, 0.047, 0.47)
    shift = index >= rng.integers(max(1, days // 3), days + 1)
    delay += extra * rng.uniform(6, 17, days) + shift * rng.choice([0, 0, -5, 7])
    chronotype = rng.normal(0, 5.2) + 4 * late - 3 * (p.schedule == "retired")
    social = rng.normal(1.4, 3.8)
    wake = np.rint(42 + 0.82 * chronotype + rest * (social + 0.9) + rng.normal(0, 2, days))
    wake = wake.astype(int).clip(31, 61)
    leave = wake + rng.integers(3, 9, days)
    back = np.rint(109 + 6 * late + delay + rng.normal(0, 3.7, days)).astype(int).clip(91, 140)
    outing = ~onsite & (rng.random(days) < 0.50)
    errands = outing[d] & (t >= rng.integers(59, 95, days)[d]) & (t < (back - 7)[d])
    present = ~(away[d] | errands | (onsite[d] & (t >= leave[d]) & (t < back[d])))
    home = np.where(onsite, back, np.where(outing, back - 7, 91))
    return_slot = np.where(onsite | outing, home, 105)
    bed = np.rint(
        145
        + chronotype
        + 0.37 * delay
        + np.r_[rest[1:], False] * social
        + rng.normal(0, rng.uniform(1.1, 3.6), days)
    )
    bed = np.maximum(bed.astype(int).clip(121, 158), home + 4)
    night = (t >= bed[d]) | ((t >= np.r_[0, (bed[:-1] - DAY).clip(0)][d]) & (t < wake[d]))
    nap = (~onsite & (rng.random(days) < rng.beta(1.8, 3.5)))[d] & (t >= 78) & (t < 82)
    sleep = present & (night | nap)

    visitors = c["guests"].copy()
    visitors[~present & (other_residents == 0)] = 0
    # Remove extra people from the actual rooms, even when the first guest is not in living.
    leaving = c["guests"] - visitors
    for counts in c.rooms.values():
        taken = np.minimum(leaving, counts)
        counts -= taken
        leaving -= taken
    guests = visitors.reshape(days, DAY).max(axis=1) > 0
    regular = rng.normal(0.45, 1.65)
    return_visit = rng.random(days) < expit(regular - 1.3 * guests - 0.65 * extra)
    arrival = return_slot + np.rint(rng.normal(rng.uniform(1, 8), 2.9, days)).astype(int).clip(1, 18)
    arrival = np.where(return_visit, arrival, bed - rng.integers(0, 10, days))
    early = (rng.random(days) < 0.12) & ~onsite
    arrival = np.where(early, np.maximum(home + 1, 95), arrival)
    sustained = rng.random(days) < expit(regular - 0.75 - guests)
    length = np.where(sustained, rng.integers(7, 23, days), rng.integers(1, 4, days))
    visit = (t >= arrival[d]) & (t < (arrival + length)[d])
    # Evening sequences include dinner first, a brief change of clothes, and a post-shower entry.
    dinner = np.maximum(home + 1, rng.integers(103, 117, days))
    bath = np.where(rng.random(days) < rng.beta(1.1, 2.1), home + 1, bed - rng.integers(3, 14, days))
    shower = (rng.random(days) < 0.78)[d] & (t >= bath[d]) & (t < (bath + rng.integers(1, 4, days))[d])
    meal = (rng.random(days) < 0.69)[d] & (t >= dinner[d]) & (t < (dinner + 4)[d])
    meal |= c["cooking"] & (t < 94)
    gaming = (rng.random(days) < 0.34)[d] & (t > (dinner + 5)[d]) & (t < (bed - 1)[d])
    focus = c["remote"] & (t >= 53) & (t < 100)
    later = (t >= (bed - rng.integers(0, 8, days))[d]) | ((t < wake[d]) & ~night)
    code = np.select(
        [
            ~present,
            sleep,
            (t == home[d]) & (onsite | outing)[d],
            shower,
            t == wake[d],
            visit,
            meal,
            later,
            focus | gaming,
            (t == 88) & rest[d],
        ],
        [0, 1, 5, 2, 2, 1, 4, 1, 3, 6],
        default=7,
    ).astype("i1")
    for j, name in enumerate(ROOMS[1:], 1):
        c.rooms[name] += code == j
    residents = other_residents + present
    people = residents + visitors
    c.data.update(
        p1=code,
        sleep=sleep,
        residents=residents,
        guests=visitors,
        people=people,
        exercise=(rng.random(days) < 0.22)[d]
        & present
        & ~sleep
        & (t >= return_slot[d])
        & (t < (return_slot + 6)[d]),
        shower=shower & (code == 2),
        cooking=meal & (c.rooms["kitchen"] > 0),
        gaming=gaming & (code == 3),
    )
    if not np.array_equal(sum(c.rooms.values()), people):
        raise ValueError("occupancy not conserved")
    return c
