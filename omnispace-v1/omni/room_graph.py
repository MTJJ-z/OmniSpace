"""Directed candidate links for scoring the quiet, two-bathroom simulation.

All cuts are counterfactual changes to the predictor. Registry membership,
the observation stream, and the set of authorised actions stay untouched.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import room_channels as c

WIDTH = 24
DEPTH = 2
KEY = 4
READOUT = 32
NEURAL = (
    "dense",
    "object_local",
    "entity_static",
    "object_static",
    "entity_weight",
    "object_weight",
    "entity_gate",
    "object_gate",
)
RELATIONS = ("fixture", "room", "other_bath", "shared")
PRIORS = (3.0, 1.0, 0.16, 0.54)
ROOM0 = tuple(range(c.WIDTH))
ROOM1 = tuple(range(c.WIDTH, 2 * c.WIDTH))
SHARED = tuple(range(2 * c.WIDTH, c.COUNT))


def slot(bay, role):
    if bay == 2:
        return 2 * c.WIDTH + c.SHARED.index(role)
    return bay * c.WIDTH + c.BATH.index(role)


def selected(bay, *roles):
    return tuple(slot(bay, k) for k in roles)


# Exactly one directed link per intervention in either granularity.
SINGLES = {
    "meter": (slot(0, "power"), c.TARGET),
    "flow": (slot(0, "water"), c.TARGET),
    "presence": (slot(0, "bath_occupied"), c.TARGET),
    "climate": (slot(0, "temperature"), c.TARGET),
    "other_heat": (slot(1, "heating"), c.TARGET),
    "screen": (slot(2, "playing"), c.TARGET),
    "ambient": (slot(2, "outside"), c.TARGET),
    "calendar": (slot(2, "weekend"), c.TARGET),
    "through_flow": (slot(1, "water"), slot(0, "water")),
    "through_meter": (slot(1, "power"), slot(0, "power")),
    "through_sofa": (slot(2, "playing"), slot(2, "living_occupied")),
    "through_climate": (slot(2, "outside"), slot(0, "temperature")),
}
# All incident edges of these node groups. A compact schedule actually removes
# the nodes, rather than treating a zero matrix entry as a latency saving.
GROUPS = {
    "second_room": ROOM1,
    "second_sensors": selected(1, "temperature", "humidity", "bath_occupied", "water"),
    "second_meter": selected(1, "power"),
    "lounge": selected(2, "playing", "living_occupied"),
    "clock": selected(2, "late", "weekend"),
    "weather": selected(2, "outside"),
    "room_sensors": selected(0, "temperature", "humidity", "bath_occupied", "water"),
    "both_meters": selected(0, "power") + selected(1, "power"),
}
CUTS = (*SINGLES, *GROUPS, "cross_bath", "all")
COMPACT = ("second_room", "second_sensors", "second_meter", "lounge", "clock")


@dataclass(frozen=True)
class Graph:
    members: tuple[tuple[int, ...], ...]
    # [receiver][source]. Self information has its own residual path.
    links: tuple[tuple[int, ...], ...]

    @property
    def edges(self):
        return sum(r >= 0 for row in self.links for r in row)


def graph(layout: int, unit: str, cut: str | None = None):
    if cut is not None and cut not in CUTS:
        raise ValueError("未登记的遮挡")
    nodes = c.clusters(layout, unit)
    fixture = {j: group[0] for group in c.clusters(layout, "object") for j in group}
    removed = set(GROUPS.get(cut, ()))
    groups = tuple(g for g in nodes if not removed.intersection(g))
    if c.TARGET not in groups[0] or removed != {j for g in nodes if removed.intersection(g) for j in g}:
        raise ValueError("成组遮挡跨过对象边界")

    def rel(dst, src):
        if src == dst or cut == "all":
            return -1
        if cut in SINGLES:
            a, b = SINGLES[cut]
            if a in src and b in dst:
                return -1
        u, v = src[0], dst[0]
        if fixture[u] == fixture[v]:
            return 0
        if c.ZONES[u] == c.ZONES[v]:
            return 1
        if 2 in (c.ZONES[u], c.ZONES[v]):
            return 3
        return -1 if cut == "cross_bath" else 2

    return Graph(groups, tuple(tuple(rel(dst, src) for src in groups) for dst in groups))
