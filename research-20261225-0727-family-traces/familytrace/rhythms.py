"""Independent calendar replay for persistence, supper, laundry, and motion during long stays."""

import argparse

import numpy as np
from homelearn.runtime import read, save, signature

from .exposure import SIX
from .housework import RICE, TV_W, WASHER
from .integrated import BASE, FROZEN, PLAN, cases, identity, worlds
from .layout import COOK, DAY, EAT, SHOWER, edges, rises
from .run import files
from .sensors import motion
from .variation import choices, integrate

CACHE = BASE / "calendar"
BINS = ((1, 10), (10, 30), (30, 60), (60, 1000000))


def source():
    if read(FROZEN) != identity():
        raise ValueError("frozen study changed")
    return dict(parent=signature(identity()), replay=files(("rhythms",)))


def long_stays(b):
    d = b.loads
    for r in SIX:
        visits = d.awake[:, r] > 0
        x = motion(b, r)
        start, end = edges(visits)
        ok = (start > 0) & (end < len(x))
        first = rises(x)
        for lo, hi in BINS:
            keep = ok & ((end - start) >= lo) & ((end - start) < hi)
            a, z = start[keep], end[keep]
            fired = first.searchsorted(z) - first.searchsorted(a)
            after = first.searchsorted(z) - first.searchsorted(np.minimum(a + 3, z))
            yield dict(
                lower=lo,
                visits=len(a),
                minutes=int((z - a).sum()),
                no_burst=int((fired == 0).sum()),
                no_later=int((after == 0).sum()),
                bursts=int(fired.sum()),
            )


def individual(d):
    """Compute half-year ratios from physical visits. Count a fragmented cooking shift once per meal period."""
    m = d.life.members
    days = d.life.case.days
    boundary = days // 2
    for i, tasks in enumerate(d.life.task[:m]):
        showers = rises(tasks == SHOWER)
        for part, (a, z) in enumerate(((0, boundary), (boundary, days))):
            at = showers[(showers >= a * DAY) & (showers < z * DAY)] % DAY
            shift = (tasks[a * DAY : z * DAY] == COOK).reshape(-1, DAY)[:, 990:].any(axis=1)
            any_cook = (
                (d.life.task[:m, a * DAY : z * DAY] == COOK)
                .reshape(m, -1, DAY)[:, :, 990:]
                .any(axis=(0, 2))
            )
            yield dict(
                member=i,
                half=part,
                evening=int(((at >= 990) | (at < 240)).sum()),
                showers=len(at),
                cook=int(shift.sum()),
                dinners=int(any_cook.sum()),
            )


def summary(d):
    z = d.life.n
    m = d.life.members
    supper = (d.life.task[:m] == EAT).any(axis=0).reshape(-1, DAY)[:, 990:]
    tv = (d[TV_W] > 0).reshape(-1, DAY)[:, 990:]
    rice = rises(d[RICE] > 50)
    washer = rises(d[WASHER] > 0)
    minutes = np.diff(washer)
    half = []
    split = (d.life.case.days // 2) * DAY
    for i, (a, b) in enumerate(((0, split), (split, z))):
        j = slice(a // DAY, b // DAY)
        half.append(
            dict(
                half=i,
                tv=int((tv[j] & supper[j]).sum()),
                supper=int(supper[j].sum()),
                rice=int(((rice >= a) & (rice < b)).sum()),
                days=(b - a) // DAY,
                washer=int(((washer >= a) & (washer < b)).sum()),
            )
        )
    return dict(
        half=half,
        gaps=minutes.tolist(),
        tv_sup=int((tv & supper).sum()),
        supper=int(supper.sum()),
        supper_days=int(supper.any(axis=1).sum()),
        viewing_days=int((supper & tv).any(axis=1).sum()),
        check=dict(tv_min=int((d[TV_W] > 0).sum()), rice=len(rice), washes=len(washer)),
    )


def record(c):
    pair, _ = worlds(c)
    rows = {arm: summary(d) for arm, d in zip(PLAN["arms"], pair, strict=True)}
    d = pair[-1]
    motion_rows = []
    if d.life.members == 3:
        motion_rows = list(long_stays(integrate(d, choices(d.life))))
    return dict(
        home=c.key, members=d.life.members, rows=rows, person=list(individual(d)), motion=motion_rows
    )


def run():
    stamp = source()
    checks = {}
    for i, c in enumerate(cases("audit"), 1):
        path = CACHE / (c.key + ".json")
        if not path.exists():
            row = record(c)
            save(path, dict(source=stamp, data=row, checksum=signature(row)))
        item = read(path)
        if (
            item["source"] != stamp
            or item["data"]["home"] != c.key
            or item["checksum"] != signature(item["data"])
        ):
            raise ValueError("cached calendar mismatch")
        checks[c.key] = item["checksum"]
        if i % 20 == 0 or i == 1:
            print("second replay", i, c.key, flush=True)
    if source() != stamp:
        raise ValueError("changed inputs")
    save(CACHE / "complete.json", dict(source=stamp, checks=checks))
    print("replayed", len(checks), signature(checks))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run()
