"""Retrospective tests. Sequence matching uses receipt time only, attribution uses private state."""

import numpy as np
import pyarrow.parquet as pq
from homelearn.runtime import read

from .chains import BELL, CONTACT, STOVE, sequence
from .layout import COOK, FETCH, rises
from .run import location


def interrupted(loads):
    n = loads.life.n
    ticks = np.arange(n)
    rings = rises(loads[BELL])
    rings = rings[(rings > 25) & (rings + 13 < n)]
    matches = sequence(rings, ticks[loads[CONTACT]], ticks, loads[STOVE], 1)
    # Was the person at the hob also the person at the door and then back at the hob?
    task = loads.life.task[: loads.life.members]
    owner = np.zeros(len(rings), bool)
    for person in task:
        t = np.flatnonzero(person[rings] == COOK)
        for j in t:
            after = person[rings[j] + 1 : rings[j] + 14]
            fetch = np.flatnonzero(after[:7] == FETCH)
            if len(fetch) and (after[fetch[0] + 1 :] == COOK).any():
                owner[j] = True
    return rings, matches, owner


def grid_test(loads, rings, match):
    """Point samples at every possible polling phase. No event counters, no future interpolation."""
    ticks = np.arange(loads.life.n)
    grid = []
    door = loads[CONTACT]
    power = loads[STOVE]
    for step in (1, 2, 5, 10):
        for phase in range(step):
            take = rings % step == phase
            t = ticks[phase::step]
            seen = sequence(rings[take], t[door[t]], t, power[phase::step], 1)
            grid.append(
                dict(
                    step=step,
                    phase=phase,
                    rings=len(rings),
                    sampled=int(take.sum()),
                    chains=int(match.sum()),
                    sampled_chains=int(match[take].sum()),
                    observed=int(seen.sum()),
                    recovered=int((seen & match[take]).sum()),
                )
            )
    if grid[0]["recovered"] != match.sum():
        raise ValueError("minute clock")
    return grid


def delivered(case):
    _, folder = location(case)
    names = [x["name"] for x in read(folder / "channels.json")]
    if not all(name in names for name in (BELL, CONTACT, STOVE)):
        return None
    codes = [names.index(k) for k in (BELL, CONTACT, STOVE)]
    data = pq.read_table(
        folder / "packets.parquet",
        columns=["received_s", "channel", "value"],
        filters=[("channel", "in", codes)],
        use_threads=False,
    )
    t, channels, power = [v.to_numpy() for v in data.columns]
    bell = t[(channels == codes[0]) & (power > 0)]
    door = t[(channels == codes[1]) & (power > 0)]
    stove = t[channels == codes[2]]
    y = power[channels == codes[2]]
    return dict(
        bell=bell, door=door, stove=stove, power=y, reports=bell[sequence(bell, door, stove, y, 60)]
    )


def link(real, reports):
    pairs = np.full(len(real), -1, dtype=int)
    j = 0
    for i, at in enumerate(real):
        j = max(j, int(reports.searchsorted(at)))
        if j < len(reports) and reports[j] - at <= 120:
            pairs[i] = j
            j += 1
    return pairs


def attribute(times, packets):
    keys = ["absent", "matched", "no_bell", "no_low", "no_door", "no_high", "ordering"]
    counts = dict.fromkeys(keys, 0)
    if packets is None:
        counts["absent"] = len(times)
        return counts
    y = packets["power"]
    low = packets["stove"][(y > 90) & (y < 500)]
    high = packets["stove"][y > 650]
    for at, j in zip(times, link(times, packets["reports"]), strict=True):
        if j >= 0:
            counts["matched"] += 1
            continue
        # Broad receipt windows, in fixed order. Failures may overlap and these are not causes.
        for key, series, delay in [
            ("no_bell", packets["bell"], 2),
            ("no_low", low, 7),
            ("no_door", packets["door"], 9),
            ("no_high", high, 15),
        ]:
            lo = at + 60 if key == "no_high" else at
            if series.searchsorted(lo) == series.searchsorted(at + 60 * delay, side="right"):
                counts[key] += 1
                break
        else:
            counts["ordering"] += 1
    return counts


def inspect(loads, summary):
    case = loads.life.case
    rings, match, owner = interrupted(loads)
    grid = grid_test(loads, rings, match)
    packets = delivered(case)
    truth = rings[match] * 60
    detected = attribute(truth, packets)
    if (
        len(truth) != summary["chain"]
        or sum(detected.values()) != len(truth)
        or detected["matched"] != summary["matched_chain"]
        or detected["absent"] + summary["visible_chain"] != len(truth)
        or (0 if packets is None else len(packets["reports"])) != summary["reported_chain"]
    ):
        raise ValueError((case.key, "timeline replay changed"))
    actual = rings[owner] * 60
    real_matches = 0 if packets is None else int((link(actual, packets["reports"]) >= 0).sum())
    life = loads.life
    heads = loads.occupied.sum(axis=1)
    door = rises(loads[CONTACT])
    door = door[door > 0]
    stable = heads[door] == heads[door - 1]
    captures = dict(
        rings=len(rings),
        same_person=len(actual),
        signal=int(match.sum()),
        same_signal=int((match & owner).sum()),
        same_report=real_matches,
        same_installed=len(actual) if packets is not None else 0,
        reports=summary["reported_chain"],
        doors=len(door),
        no_delta=int(stable.sum()),
        pickup_no_delta=int((stable & life.flags["pickup"][door]).sum()),
        incoming=int((heads[door] > heads[door - 1]).sum()),
        outgoing=int((heads[door] < heads[door - 1]).sum()),
    )
    pairs = np.full(len(truth), -1) if packets is None else link(truth, packets["reports"])
    return grid, detected, captures, (rings, match, pairs, packets is not None)
