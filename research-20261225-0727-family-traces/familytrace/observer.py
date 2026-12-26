"""Receipt-only summaries. This module has no calendar, actor, appliance or simulation imports."""

import numpy as np

DAY_S = 86400


def candidate_edits(target, mode):
    """Which consecutive positive readings disagree? Only use messages already received."""
    value = target["value"]
    t = target["received_s"]
    other = mode["received_s"]
    off = other[mode["value"] == 0]
    diff = (value[:-1] != value[1:]) & (value[:-1] > 0) & (value[1:] > 0)
    j = np.flatnonzero(diff) + 1
    # A mode stop after the previous temperature report can explain a new setting.
    between = off.searchsorted(t[j], side="right") != off.searchsorted(t[j - 1], side="right")
    last = other.searchsorted(t[j], side="right") - 1
    active = (last >= 0) & (mode["value"][last] > 0) if len(other) else np.zeros(len(j), bool)
    return j, {
        "target": np.ones(len(j), bool),
        "no_intervening_stop": ~between,
        "latest_mode_on": active,
        "both": active & ~between,
    }


def evenings(mode, target):
    """First observed off-to-on per evening. Require a new setting within two minutes either side."""
    ticks = mode["received_s"]
    val = mode["value"]
    candidates = 1 + np.flatnonzero((val[:-1] == 0) & (val[1:] > 0))
    settings = target["received_s"]
    used = set()
    records = []
    for j in candidates:
        t = int(ticks[j])
        day = t // DAY_S
        if not 990 * 60 <= t % DAY_S < DAY_S - 120 or day in used:
            continue
        used.add(day)
        a, z = settings.searchsorted([t - 120, t + 121])
        # Use the most recent packet by the deadline. An ambiguous first start consumes its day.
        if a == z or target["value"][z - 1] <= 0:
            continue
        records.append(
            dict(t=t, day=day, mode=int(val[j]), value=int(target["value"][z - 1]), ready=t + 120)
        )
    return records


def sequences(records, days):
    """Use the full range, not a chain of adjacent comparisons that can drift across the night."""
    for i in range(len(records) - days + 1):
        window = records[i : i + days]
        if window[-1]["day"] - window[0]["day"] != days - 1:
            continue
        if len({x["mode"] for x in window}) != 1:
            continue
        if np.ptp([x["t"] % DAY_S for x in window]) > 90 * 60:
            continue
        if np.ptp([x["value"] for x in window]) > 1:
            continue
        yield i
