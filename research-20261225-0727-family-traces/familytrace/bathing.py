"""A shower visit can contain dry preparation, pauses and drying. Do not infer visits from flow."""

from dataclasses import dataclass, replace

import numpy as np
from homelearn.world.house import stream

from .layout import SHOWER, edges

WATER = "home.water.flow"
SHOWER_METER = "bath.shower.flow"


@dataclass(frozen=True)
class Visits:
    start: np.ndarray
    end: np.ndarray
    owner: np.ndarray

    @classmethod
    def from_life(cls, life):
        present = life.task[: life.members] == SHOWER
        a, z = edges(present.any(axis=0))
        actor = present[:, a].argmax(axis=0)
        if not np.all(present[actor, z - 1]):
            raise ValueError("visit changed owner")
        return cls(a, z, actor)

    def full(self, n):
        keep = (self.start > 0) & (self.end < n)
        return Visits(self.start[keep], self.end[keep], self.owner[keep])


def water_patterns(d, v):
    life = d.life
    rng = stream(life.case.seed, "shower-valve")
    use = rng.normal(0, 0.79, life.members)
    stops = rng.beta(2.1, 2.8, life.members)
    # Flow depends mainly on a stable fixture and individual setting, with supply variation.
    fixture = rng.uniform(6.6, 11.7)
    setting = rng.uniform(0.80, 1.0, life.members)
    on = np.zeros(life.n, bool)
    variable = np.zeros(life.n, np.float32)
    for a, z, i in zip(v.start, v.end, v.owner, strict=True):
        length = int(z - a)
        outside = float(d.exterior[a, 0])
        ambient = np.clip((21.0 - outside) * 0.067, -0.7, 1.15)
        desired = 1.38 + 0.36 * length + ambient + use[i] + rng.normal(0, 0.75)
        active = int(np.clip(round(desired), 1, max(1, length - 2)))
        free = length - active
        gap = 0
        if active >= 3 and free >= 3 and rng.random() < stops[i]:
            # A pause consumes part of the visit's dry time. It does not know the grouping windows.
            gap = 1 + round((free - 3) * rng.beta(1.5, 2.1))
        before = 0 if free - gap < 2 else int(rng.integers(1, min(free - gap - 1, 3) + 1))
        t = a + before
        mid = int(rng.integers(1, active)) if active > 1 else active
        pressure = fixture * setting[i] * rng.uniform(0.925, 1.075)
        for x, y in ((t, t + mid), (t + mid + gap, t + active + gap)):
            on[x:y] = True
            variable[x:y] = pressure * rng.uniform(0.97, 1.03)
    raw = d[SHOWER_METER]
    if (on & (raw == 0)).any():
        raise ValueError("unoccupied shower ran")

    def adjust(flow):
        total = d[WATER] - raw + flow
        if total.min() < -1e-5:
            raise ValueError("water accounting")
        return replace(d, signals=d.signals | {WATER: np.maximum(total, 0), SHOWER_METER: flow})

    return {"continuous": d, "timed": adjust(raw * on), "fixture": adjust(variable)}


def active_minutes(t, values, n, threshold):
    """State held between receipts. The input arrays have no device-local time or hidden labels."""
    if len(t) != len(values) or np.any(np.diff(t) < 0) or (len(t) and (t[0] < 0 or t[-1] >= n * 60)):
        raise ValueError("receipt order")
    out = np.zeros(n, bool)
    if not len(t):
        return out
    # The last receipt within each minute wins. Before the first report the state is unknown.
    minute = t // 60
    ix = np.flatnonzero(np.r_[minute[:-1] != minute[1:], True])
    at = minute[ix]
    out[at[0] :] = np.repeat(values[ix] >= threshold, np.diff(np.r_[at, n]))
    return out


def segmentation(on, v, gaps):
    """Score only full visits. Each extra onset in one visit is one duplicate, not another resident."""
    starts, ends = edges(on)
    n = len(on)
    censor = (v.start == 0) | (v.end == n)
    valid = v.full(n)
    a, b = valid.start, valid.end
    lower = v.end[0] if len(v.end) and v.start[0] == 0 else 0
    upper = v.start[-1] if len(v.start) and v.end[-1] == n else n
    results = []
    for gap in gaps:
        keep = np.r_[True, starts[1:] - ends[:-1] > gap] if len(starts) else np.array([], bool)
        begin = starts[keep]
        begin = begin[(begin >= lower) & (begin < upper)]
        hits = begin.searchsorted(b) - begin.searchsorted(a)
        matched = int(np.count_nonzero(hits))
        pieces = starts.searchsorted(b) - starts.searchsorted(a)
        joins = (hits == 0) & (pieces > 0)
        # This stricter subset asks whether eliminating a contained onset joins a different person's visit.
        previous = starts.searchsorted(a) - 1
        j = np.flatnonzero(joins & (previous >= 0))
        before = starts[previous[j]]
        owner = a.searchsorted(before, side="right") - 1
        safe = owner >= 0
        other = int((safe & (before < b[owner]) & (valid.owner[owner] != valid.owner[j])).sum())
        results.append(
            dict(
                gap=gap,
                episodes=len(a),
                censored=int(censor.sum()),
                starts=len(begin),
                matched=matched,
                duplicates=int(hits.sum()) - matched,
                extra=int(len(begin) - hits.sum()),
                merged_without_hit=int(joins.sum()),
                other_person=other,
                no_raw_start=int((pieces == 0).sum()),
            )
        )
    return results
