"""Typed slots shared by the offline graph experiment and its local inspection tool.

Indices are semantic roles in a verified snapshot. A role never names a physical
device. Re-resolve the installation mapping before reading any value.
"""

from __future__ import annotations

from math import isfinite

from .series import CHANNELS

SCHEMA = "rooms-quiet-v1"
OFFSETS = (-900, -510, -150, 0)
CHANGE_AT = -300
HORIZONS = (0, 10, 300, 1800, 7200)
TASKS = ("typical", "on10s", "on5m", "on30m", "on2h")
BATH = (
    "heating",
    "vent",
    "drying",
    "light",
    "power",
    "temperature",
    "humidity",
    "bath_occupied",
    "water",
)
SHARED = ("playing", "living_occupied", "outside", "late", "weekend")
WIDTH = len(BATH)
TYPES = BATH + SHARED
ROLES = BATH + BATH + SHARED
COUNT = len(ROLES)
TARGET = BATH.index("heating")
ZONES = (0,) * WIDTH + (1,) * WIDTH + (2,) * len(SHARED)
TYPE_IDS = tuple(TYPES.index(k) for k in ROLES)
SCALE = {name: (center, scale) for name, _, center, scale in CHANNELS}
SCALE["light"] = (0.5, 0.5)
UNITS = {"temperature": "°C", "outside": "°C", "humidity": "%", "power": "W"}
MASKED = tuple(i for i, k in enumerate(ROLES) if k in ("heating", "power"))
STATUS = ("valid", "missing", "stale", "conflict", "offline", "invalid", "prior_version")
OK, MISSING, STALE, CONFLICT, OFFLINE, INVALID, PRIOR = range(len(STATUS))
FIELDS = ("normalized", "age", *STATUS)
FRAMES = len(OFFSETS)
INPUT = len(FIELDS) * FRAMES
TTL = 120

# Each row of this table is a swap of two installation endpoints. A movable
# climate pod carries temperature and RH together even when separately exposed.
KITS = (
    ("heating", "vent", "drying", "light"),
    ("power",),
    ("temperature", "humidity"),
    ("bath_occupied",),
    ("water",),
)
POD = (1 << 2) | (1 << 3)
ADDRESSES = 1 << len(KITS)
SCENES = ("steady", "replacement", "move", "blackout", "unverified")
STEADY, REPLACE, MOVE, LOSS, UNBOUND = range(len(SCENES))


def mapping(bits: int):
    """Endpoint order to current semantic roles. This permutation is involutory."""
    if type(bits) is not int or not 0 <= bits < ADDRESSES:
        raise ValueError("未知的登记组合")
    positions = list(range(COUNT))
    for block, kinds in enumerate(KITS):
        if bits & (1 << block):
            for kind in kinds:
                a = BATH.index(kind)
                positions[a], positions[a + WIDTH] = positions[a + WIDTH], positions[a]
    return tuple(positions)


def affected(scene: int):
    if type(scene) is not int or scene not in range(len(SCENES)):
        raise ValueError("未知场景")
    if scene == MOVE:
        return tuple(i for i, j in enumerate(mapping(POD)) if i != j)
    if scene == STEADY:
        return ()
    part = KITS[0] if scene == REPLACE else (*KITS[0], *KITS[1]) if scene == LOSS else KITS[2]
    return tuple(BATH.index(k) for k in part)


# Two bits per room. An integrated heater may share its lamp with the fan.
# A temperature and RH pair can either be one pod or two independent sensors.
LAYOUTS = 16


def clusters(layout: int, unit: str):
    """Represent the same resolved channels at either node granularity."""
    if type(layout) is not int or not 0 <= layout < LAYOUTS or unit not in ("entity", "object"):
        raise ValueError("无效的节点粒度或设备组合")
    owner = list(range(COUNT))
    if unit == "object":
        for bay in (0, 1):
            offset = bay * WIDTH
            flags = layout >> (2 * bay)
            combo = ("vent", "drying") if flags & 1 else ("vent", "drying", "light")
            for k in combo:
                owner[offset + BATH.index(k)] = offset + TARGET
            if not flags & 2:
                owner[offset + BATH.index("humidity")] = offset + BATH.index("temperature")
    return tuple(tuple(j for j, k in enumerate(owner) if k == v) for v in dict.fromkeys(owner))


def normal(role: str, value: float):
    if not isfinite(value):
        raise ValueError("非有限值")
    center, scale = SCALE[role]
    return min(4.0, max(-4.0, (value - center) / scale))


def frame(role: str, value: float, age: float, state: int):
    if type(state) is not int or state not in range(len(STATUS)) or state == OK and not 0 <= age <= TTL:
        raise ValueError("字段状态无效")
    return (
        normal(role, value) if state == OK else 0.0,
        age / TTL if state == OK else 0.0,
        *(float(state == s) for s in range(len(STATUS))),
    )


def current_layout(initial: int, scene: int):
    """The kit has different lamp membership after replacement. Probe identity
    travels with the pod when exchanging the two detachable measurement sets.
    """
    if not 0 <= initial < LAYOUTS or not 0 <= scene < len(SCENES):
        raise ValueError("设备组合无效")
    if scene == REPLACE:
        return initial ^ 1
    if scene == MOVE:
        return initial & 5 | (initial & 2) << 2 | (initial & 8) >> 2
    return initial
