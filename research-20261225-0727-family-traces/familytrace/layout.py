"""Shared units, the dwelling graph and activity codes. Outside has only one human entrance."""

from collections import deque
from dataclasses import dataclass

import numpy as np
from homelearn.world.house import CONNECTIONS, Profile

DAY = 1440
LIVING, BED, BATH, KITCHEN, STUDY, ENTRY, BALCONY, SECOND, OUT = range(9)
ROOMS = ("living", "bedroom", "bath", "kitchen", "study", "entry", "balcony", "second")
N = len(ROOMS)
ZONES = ROOMS + ("outside",)
# Keep the room adjacencies, add a second bedroom and reserve balcony/outside for airflow only.
EDGES = tuple(
    (i, ROOMS.index(y))
    for i, x in enumerate(ROOMS)
    for y in CONNECTIONS.get(x, ())
    if y in ROOMS and i < ROOMS.index(y)
) + ((LIVING, SECOND),)
DOORS = np.array(EDGES, dtype=np.int8)
LEGS = EDGES + ((ENTRY, OUT),)

(
    AWAY,
    IDLE,
    SLEEP,
    DESK,
    TV,
    GAME,
    PREP,
    COOK,
    EAT,
    CLEAN,
    SHOWER,
    CHANGE,
    LAUNDRY,
    FETCH,
    WALK,
    REST,
    WASH,
) = range(17)
TASKS = (
    "out",
    "quiet",
    "sleep",
    "desk",
    "tv",
    "game",
    "prep",
    "cook",
    "meal",
    "clear",
    "shower",
    "change",
    "laundry",
    "pickup",
    "walking",
    "rest",
    "wash",
)
MOVING = np.isin(np.arange(len(TASKS)), [PREP, COOK, CLEAN, SHOWER, CHANGE, LAUNDRY, FETCH, WALK, WASH])


def routing():
    steps = np.full((N + 1, N + 1), -1, np.int8)
    for dst in range(N + 1):
        steps[dst, dst] = dst
        q = deque([dst])
        while q:
            k = q.popleft()
            for a, b in LEGS:
                v = b if k == a else a if k == b else -1
                if v >= 0 and steps[v, dst] < 0:
                    steps[v, dst] = k
                    q.append(v)
    if (steps < 0).any():
        raise ValueError("disconnected floor plan")
    return steps


NEXT = routing()


@dataclass(frozen=True)
class Case:
    key: str
    seed: int
    days: int
    group: str


@dataclass
class Life:
    case: Case
    profile: Profile
    zone: np.ndarray
    task: np.ndarray
    assigned: np.ndarray
    calendar: object
    flags: dict[str, np.ndarray]

    @property
    def n(self):
        return self.zone.shape[1]

    @property
    def members(self):
        return self.profile.home.people

    def count(self, room):
        return (self.zone == room).sum(axis=0, dtype=np.int8)


def edges(mask):
    """Half-open spans, with boundary-censored runs kept explicit."""
    ix = np.flatnonzero(np.diff(np.asarray(mask, dtype=np.int8), prepend=0, append=0))
    return ix[::2], ix[1::2]


def rises(mask):
    return np.flatnonzero(mask & ~np.r_[False, mask[:-1]])


def past(mask, length):
    cumulative = np.cumsum(mask, dtype=np.int32)
    cumulative[length:] -= cumulative[:-length]
    return cumulative > 0
