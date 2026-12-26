"""Diagnostics distinguishing a resident's change from a later device report."""

import numpy as np
from homelearn.world.house import stream
from realism.climate import month

from .building import ACTOR, MODE, SET, TEMP
from .layout import BED, DAY, edges
from .sensors import RADIO, _measure, _outages, _recovery, _send, catalog

TARGET = "bedroom.ac.target"


def changes(target):
    """A change requires consecutive positive values. A start after an observed stop does not count."""
    return 1 + np.flatnonzero((target[:-1] > 0) & (target[1:] > 0) & (target[1:] != target[:-1]))


def sessions(b, who=None):
    mode, target, owner = b.op(MODE), b.op(SET), b.op(ACTOR)
    lo, hi = edges(mode > 0)
    if not np.array_equal(lo, np.flatnonzero(owner)) or not np.array_equal(target > 0, mode > 0):
        raise ValueError("AC start or target mismatch")
    edits = changes(target)
    if who is not None and not np.array_equal(edits, np.flatnonzero(who)):
        raise ValueError("missed adjustment")
    j = lo.searchsorted(edits, side="right") - 1
    by = owner[lo[j]] if who is None else who[edits]
    task = b.loads.life
    if not ((task.zone[by.astype(int) - 1, edits] == BED) & (by >= 1)).all():
        raise ValueError("remote use outside bedroom")
    if who is None and not np.all(edits - lo[j] == 60):
        raise ValueError("unexpected baseline time")
    keep = (lo > 0) & (hi < len(mode))
    t, u = lo[keep], hi[keep]
    inside = keep[j]
    count = np.bincount(j, minlength=len(lo))[keep]
    delay = (edits - lo[j])[inside]
    different = (by != owner[lo[j]])[inside]
    repeat = mode[t[1:]] == mode[t[:-1]]
    # Compare a start to the actual final setpoint of the immediately preceding run.
    equal = target[t[1:]] == target[u[:-1] - 1]
    same = owner[t[1:]] == owner[t[:-1]]
    r = dict(
        homes=1,
        all_starts=len(lo),
        boundary=int((~keep).sum()),
        runs=len(t),
        any_change=int((count > 0).sum()),
        multiple=int((count >= 2).sum()),
        changes=int(count.sum()),
        another=int(different.sum()),
        at_60=int((delay == 60).sum()),
        under_15=int((delay < 15).sum()),
        over_hour=int((delay > 60).sum()),
        censored_changes=int((~inside).sum()),
        same_person=int((repeat & same).sum()),
        same_repeat=int((repeat & same & equal).sum()),
        new_person=int((repeat & ~same).sum()),
        new_repeat=int((repeat & ~same & equal).sum()),
        delays=delay.tolist(),
    )
    if len(delay) != r["changes"]:
        raise ValueError("spell count")
    months = month(task.calendar["day_of_year"][::144])
    seasonal = []
    for code, period, months_of_year in ((1, "summer", [6, 7, 8]), (2, "winter", [12, 1, 2])):
        a = t[(mode[t] == code) & np.isin(months[t // DAY], months_of_year)]
        active = (mode == code) & np.isin(months, months_of_year).repeat(DAY)
        lengths = (u - t)[(mode[t] == code) & np.isin(months[t // DAY], months_of_year)]
        z = target[active].astype(int)
        usual = int(np.bincount(z).argmax()) if len(z) else 0
        seasonal.append(
            dict(
                period=period,
                runs=len(a),
                minutes=len(z),
                under_two_h=int((lengths <= 120).sum()),
                five_starts=int(len(a) >= 5),
                fixed_start=int(len(a) >= 5 and np.unique(target[a]).size == 1),
                users=int(bool(len(z))),
                mode_25_26=int(usual in (25, 26)),
                low=int((target[a] < 20).sum()),
                start_24_28=int(((target[a] >= 24) & (target[a] <= 28)).sum()),
                active_24_28=int(((z >= 24) & (z <= 28)).sum()),
                start_temp=float(b.climate[a, BED, TEMP].sum(dtype=float)),
                set_sum=int(target[a].sum()),
                duration=lengths.tolist(),
            )
        )
    return r, seasonal


def messages(b):
    """Reproduce just the target channel using the same device clock, gateway and packet rules."""
    seed = b.loads.life.case.seed
    n = b.loads.life.n
    for channel, p in enumerate(catalog(b)):
        if p.name == TARGET:
            gateway = _outages(n, stream(seed, "gateway"), 18, True)
            local = _outages(n, stream(seed, "outage/" + p.link + "/" + p.device), RADIO[p.link].interval)
            data, _ = _send(_measure(b, p), p, channel, seed, *_recovery(local | gateway))
            return data[np.argsort(data["received_s"], kind="stable")]
    return None


def reconcile(target, packet, limit):
    edits = changes(target)
    if packet is None:
        return dict(limit=limit, homes=0, all_edits=len(edits), equipped=0, reported=0, linked=0)
    candidates = changes(packet["value"])
    receive = packet["received_s"][candidates]
    new = packet["value"][candidates]
    # Match by receipt time only, consuming at most one true change per message.
    # The synthetic annotation is strictly for scoring, never available to the candidate detector.
    linked = 0
    used = np.zeros(len(edits), bool)
    seconds = edits * 60
    for at, val in zip(receive, new, strict=True):
        low, high = seconds.searchsorted([at - limit, at + 1])
        for index in range(low, high):
            if not used[index] and val == target[edits[index]]:
                used[index] = True
                linked += 1
                break
    return dict(
        limit=limit,
        homes=1,
        all_edits=len(edits),
        equipped=len(edits),
        reported=len(candidates),
        linked=linked,
    )
