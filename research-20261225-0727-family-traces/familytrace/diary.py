"""Check daily time coverage and the intervals separating people, activities and signals."""

import numpy as np

from .chains import BELL, CONTACT, STOVE
from .layout import (
    CLEAN,
    COOK,
    DAY,
    DESK,
    EAT,
    FETCH,
    GAME,
    IDLE,
    LAUNDRY,
    OUT,
    PREP,
    REST,
    SHOWER,
    SLEEP,
    TV,
    WASH,
    edges,
    rises,
)


def person_days(life):
    here = life.zone[: life.members].reshape(-1, DAY) != OUT
    task = life.task[: life.members].reshape(-1, DAY)
    meals = task == EAT
    preparing = np.isin(task, [PREP, COOK, CLEAN, LAUNDRY])
    counts = np.zeros_like(meals)
    counts[:, 0] = meals[:, 0]
    counts[:, 1:] = meals[:, 1:] & ~meals[:, :-1]
    total = counts.sum(axis=1)
    records = []
    for name, mask in [
        ("all", np.ones(len(here), bool)),
        ("all_day_home", here.all(axis=1)),
        ("part_day_home", here.any(axis=1) & ~here.all(axis=1)),
        ("all_day_away", ~here.any(axis=1)),
    ]:
        q = task[mask]
        records.append(
            dict(
                scope=name,
                person_days=len(q),
                no_meal=int((total[mask] == 0).sum()),
                one_meal=int((total[mask] == 1).sum()),
                at_least_two=int((total[mask] >= 2).sum()),
                meal_minutes=int(meals[mask].sum()),
                chore_minutes=int(preparing[mask].sum()),
                home_minutes=int(here[mask].sum()),
                quiet_minutes=int((q == IDLE).sum()),
                sleep_minutes=int((q == SLEEP).sum()),
                rest_minutes=int((q == REST).sum()),
                hygiene_minutes=int(np.isin(q, [SHOWER, WASH]).sum()),
                desk_minutes=int((q == DESK).sum()),
                screen_minutes=int(np.isin(q, [TV, GAME]).sum()),
            )
        )
    return records


def transitions(d):
    life = d.life
    a, b = edges(d["bath.shower.flow"] > 0)
    day = (a - 990) // DAY
    night = (a - 990) % DAY < 570
    owner = (life.task[:, a] == SHOWER).argmax(axis=0)
    same_evening = (day[1:] == day[:-1]) & night[1:] & night[:-1]
    same_evening &= (day[1:] >= 0) & (day[1:] < life.case.days - 1)
    other = owner[1:] != owner[:-1]
    gaps = (a[1:] - b[:-1])[same_evening & other]
    starts = rises(d[CONTACT])
    closed = np.diff(starts) <= 10
    fetch = life.flags["pickup"][starts]
    incoming = life.flags["arrival"][starts]
    mix = (incoming[:-1] & fetch[1:]) | (fetch[:-1] & incoming[1:])
    seconds = rises(d[BELL])
    pickups = rises((life.task == FETCH).any(axis=0))

    def interval(before, after, max_gap):
        idx = np.searchsorted(after, before, side="right")
        valid = idx < len(after)
        delay = after[idx[valid]] - before[valid]
        return delay[delay <= max_gap]

    latch = interval(seconds, pickups, 7)
    hob = d[STOVE]
    wait = life.flags["wait"]
    prog_start, prog_end = edges(d["balcony.washer.watts"] > 0)
    valid = (prog_start > 0) & (prog_end < life.n)
    summary = dict(
        shower_pairs=int(same_evening.sum()),
        different_member=len(gaps),
        close_entries=int(closed.sum()),
        close_arrival_pickup=int((mix & closed).sum()),
        wash_cross_day=int((valid & (prog_start // DAY != (prog_end - 1) // DAY)).sum()),
        tv_cross_day=int(
            ((d["living.tv.watts"][DAY::DAY] > 0) & (d["living.tv.watts"][DAY - 1 : -1 : DAY] > 0)).sum()
        ),
    )
    timings = {
        "other_person_shower": gaps,
        "wait_before_shower": wait[wait > 0],
        "ring_then_pickup_7": latch,
        "arrival_pickup_10": np.diff(starts)[mix & closed],
        "door_to_door": np.diff(starts),
        "wash_duration": (prog_end - prog_start)[valid],
        "shower_duration": (b - a)[(a > 0) & (b < life.n)],
        "hob_pause": interval(rises((hob > 90) & (hob < 500)), rises(hob > 650), 13),
    }
    return summary, timings
