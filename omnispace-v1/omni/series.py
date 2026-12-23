"""Shared, dependency-free observation transform for training and offline prediction."""

from __future__ import annotations

import math

REVISION = "observed-10x18-v1"
# semantic channel, Object group, numeric centre, scale
CHANNELS = (
    ("playing", "tv", 0.5, 0.5),
    ("living_occupied", "living", 0.5, 0.5),
    ("bath_occupied", "bath", 0.5, 0.5),
    ("water", "bath", 0.5, 0.5),
    ("humidity", "probe", 62.0, 18.0),
    ("temperature", "probe", 23.0, 6.0),
    ("heating", "heater", 0.5, 0.5),
    ("vent", "heater", 0.5, 0.5),
    ("drying", "heater", 0.5, 0.5),
    ("power", "power_meter", 600.0, 600.0),
    ("end_age", "bath", 10.0, 25.0),
    ("weekend", "clock", 0.5, 0.5),
    ("late", "clock", 21.0, 2.0),
    ("return30", "routine", 0.5, 0.5),
    ("door", "bath", 0.5, 0.5),
    ("member_known", "living", 0.5, 0.5),
    ("outside", "clock", 14.0, 12.0),
    ("elapsed_play", "tv", 3.0, 10.0),
)
NAMES = tuple(c[0] for c in CHANNELS)
GROUPS = tuple(dict.fromkeys(c[1] for c in CHANNELS))
MEMBERSHIP = tuple(GROUPS.index(c[1]) for c in CHANNELS)
# Same-source LED and panel are not features in any view. In the typical
# view the independent meter and historical shutdown behaviour are removed too.
HIDE_TYPICAL = frozenset(("heating", "power", "return30"))
HIDDEN_INDEX = tuple(i for i, name in enumerate(NAMES) if name in HIDE_TYPICAL)
HISTORY = 7
OFFSETS = (-600, -120, 0)
STEPS = HISTORY + len(OFFSETS)
FIELDS = ("normalized", "valid", "age", "invalid")
ACTION = ("quiet", "remind", "heat_only")
FUTURE = ("on10s", "bath5m", "play5m", "self30m", "on2h", "reopen2h", "duration2h", "self_minutes")
REGRESSION = ("duration2h", "self_minutes")
TYPICAL = ("typical",)
INTENT = ("goal", "value", "delay10")
TASKS = TYPICAL + FUTURE + INTENT
# Direction here denotes permissible information flow in a predictive model,
# never a change to physical adjacency or an authorization.
RELATIONS = (
    ("tv", "living", "playback"),
    ("living", "tv", "viewer"),
    ("living", "bath", "cross_room"),
    ("bath", "living", "cross_room"),
    ("probe", "bath", "measures"),
    ("bath", "probe", "conditions"),
    ("heater", "bath", "affects"),
    ("bath", "heater", "context"),
    ("heater", "power_meter", "load"),
    ("power_meter", "heater", "meter"),
    ("clock", "living", "time"),
    ("clock", "bath", "time"),
    ("clock", "heater", "time"),
    ("routine", "living", "history"),
    ("routine", "heater", "history"),
    ("tv", "heater", "watch_context"),
    ("probe", "heater", "climate"),
)
EDGE_NAMES = tuple(dict.fromkeys(e[2] for e in RELATIONS))


def frame(values, ages=None, invalid=()):
    """Use explicit missingness. No forward fill or interpolation."""
    ages = ages or {}
    result = []
    for name, _, center, scale in CHANNELS:
        v = values.get(name)
        age = ages.get(name)
        valid = (
            name not in invalid
            and type(v) in (bool, int, float)
            and math.isfinite(v)
            and (age is None or 0 <= age <= 120)
        )
        normal = max(-4, min(4, (float(v) - center) / scale)) if valid else 0.0
        freshness = min(1, max(0, age / 120)) if age is not None and math.isfinite(age) else 0.0
        result.append(
            [normal, float(valid), freshness, float(v is not None and not valid or name in invalid)]
        )
    return result


def sequence(history, now):
    if len(now) != len(OFFSETS):
        raise ValueError("需要三个独立的现场截面")
    return (
        [frame({}) for _ in range(max(0, HISTORY - len(history)))]
        + list(history[-HISTORY:])
        + list(now)
    )


def select_view(series, typical=False, drop=()):
    if len(series) != STEPS:
        raise ValueError("历史长度不符")
    banned = (HIDE_TYPICAL if typical else frozenset()) | frozenset(drop)
    return [
        [
            [0.0] * len(FIELDS) if name in banned else list(values)
            for name, values in zip(NAMES, step, strict=True)
        ]
        for step in series
    ]


def observation(snapshot):
    """Map the approved H-07 Object snapshot to the exact same frame format."""
    from .h07 import HEATER, TV
    from .world import BATH, LIVING

    values, ages, invalid = {}, {}, set()
    for name, obj, key in (
        ("playing", TV, "playing"),
        ("living_occupied", LIVING, "occupied"),
        ("bath_occupied", BATH, "occupied"),
        ("water", BATH, "water"),
        ("humidity", BATH, "humidity"),
        ("temperature", BATH, "temperature"),
        ("heating", HEATER, "heating"),
        ("vent", HEATER, "vent"),
        ("drying", HEATER, "drying"),
        ("power", "ha/meter", "power"),
    ):
        fact = snapshot.fact(obj, key)
        if fact.valid:
            values[name] = fact.value
            ages[name] = max(
                snapshot.at - r["observed_at"] for r in fact.evidence if r["validity"] == "valid"
            )
        elif fact.validity != "missing":
            invalid.add(name)
    return values, ages, invalid
