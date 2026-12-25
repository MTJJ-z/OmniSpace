"""Separate contiguous bathroom visits at an actor change, even with zero empty minutes."""

import numpy as np

from .bathing import Visits
from .layout import SHOWER, edges


def by_person(life):
    people = life.task[: life.members] == SHOWER
    if np.any(people.sum(axis=0, dtype=np.int16) > 1):
        raise ValueError("simultaneous shower use")
    return segments(people)


def segments(people):
    """One row per continuous visit by one resident. End and start may be equal."""
    n = people.shape[1]
    starts, ends, owner = [], [], []
    for i, series in enumerate(people):
        a, b = edges(series)
        starts.append(a)
        ends.append(b)
        owner.append(np.full(len(a), i, int))
    start = np.concatenate(starts)
    order = start.argsort(kind="stable")
    u = Visits(start[order], np.concatenate(ends)[order], np.concatenate(owner)[order])
    if (u.start[1:] < u.end[:-1]).any() or (u.end > n).any():
        raise ValueError("invalid visit order")
    return u
