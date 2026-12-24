"""Event-time projections of the synthetic seven evenings. No simulator or device writes."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from functools import lru_cache

from .h07 import HEATER, START, TV, living_graph, sample
from .memory import DAY
from .replay import Snapshot
from .series import HISTORY, NAMES, OFFSETS, frame, observation, sequence
from .world import BATH, LIVING, Edge, Node

HOME = "watch-demo"
SPAN = 7200
WEEK = 7
MAX_UNITS = 99
ASK_DAY = 7
REPLY_DAY = 8
CHECK_DAY = 9
DAYS = ("一", "二", "三", "四", "五", "六", "日")


@dataclass(frozen=True)
class Night:
    title: str
    hour: int
    minute: int
    heating: bool
    off_after: int | None = None
    end_age: int | None = None


# Only known outcomes are scheduled. Durations for off_after are in minutes.
NIGHTS = (
    Night("周一", 21, 0, True, 30),
    Night("周二", 21, 10, True, 50),
    Night("周三", 20, 50, False),
    Night("周四", 21, 20, True, 20),
    Night("周五", 20, 30, True),
    Night("周六", 20, 30, False),
    Night("周日", 21, 0, True),
    Night("下周一", 21, 0, True),
    Night("下周二", 21, 0, False),
    Night("下周三", 20, 56, True, end_age=6),
    Night("下周四", 21, 0, True, end_age=2),
    Night("对照夜", 21, 0, True, 30),
)
CONTROL_DAY = len(NIGHTS) - 1
MODE_CHANGES = {"self": False, "requested_off": False, "reopen": True, "timer": False}

# The published story only supplies the sequence on Friday. The exact offsets
# for dialogue and synthetic sensor values are illustration, not claims about the source.
FRIDAY_ASK = 30
FRIDAY_REPLY = 60
FRIDAY_OFF = 90
SUNDAY_NOTE = "睡前曾自行关闭，具体时刻不详。"
STOPS = (0, 10, 60, 300, 600, 1200, 1800, 2400, 3600, SPAN)
FACTS = {
    "playing": (TV, "playing"),
    "living": (LIVING, "occupied"),
    "occupied": (BATH, "occupied"),
    "water": (BATH, "water"),
    "drying": (HEATER, "drying"),
    "heating": (HEATER, "heating"),
    "vent": (HEATER, "vent"),
    "meter": ("ha/meter", "power"),
    "humidity": (BATH, "humidity"),
    "temperature": (BATH, "temperature"),
}


def start(day):
    night = NIGHTS[day]
    return START - 7 * DAY + day * DAY + (night.hour - 21) * 3600 + night.minute * 60


def at_day(s, day):
    return s["now"] if day == s["day"] else SPAN


DEVICE_FIELDS = ("heating", "drying", "vent")
DEVICE_INPUTS = (*DEVICE_FIELDS, "power", "return30")


def version_at(s, day, cut):
    """Select a binding by simulated time. Older saves only have their current epoch."""
    swaps = s.get("replacements", ())
    if not swaps:
        return s["version"]
    at = start(day) + cut
    return next((r["version"] for r in reversed(swaps) if r["at"] <= at), swaps[0]["version"] - 1)


def replacements(s, day, cut):
    return [r for r in s.get("replacements", ()) if r["day"] == day and r["time"] <= cut]


def relevant_edit(s, e):
    return (
        e.get("member", s["member"]) == s["member"] and e.get("version", s["version"]) == s["version"]
    )


def changes(s, day, cut):
    # Keep the member's older observations in the timeline. A later switch
    # changes which fields are usable, never which member made an exception.
    return [
        e
        for e in s["edits"]
        if e["day"] == day and e["time"] <= cut and e.get("member", s["member"]) == s["member"]
    ]


def witness(s, day, cut):
    """Edits in the input history, scoped to this person and the saved cursor."""
    return [
        e["index"]
        for i in range(max(0, day - HISTORY), day + 1)
        for e in changes(s, i, cut if i == day else SPAN)
    ]


def changes_until(s, day, cut):
    version = version_at(s, day, cut)
    # A new unit does not inherit channel values, the old relay wiring or
    # the scripted remainder of this night. Room observations can survive.
    config = {}
    if replacements(s, day, cut):
        config.update(dict.fromkeys(DEVICE_FIELDS, "missing"))
    if version > 1:
        config["shared"] = None
    for event in changes(s, day, cut):
        source = event.get("version", version_at(s, day, event["time"]))
        for key, value in event["change"].items():
            if source == version or key not in (*DEVICE_FIELDS, "shared", "exception"):
                config[key] = value
    return config


def trace(s, day, cut):
    """Return only the prefix. Forking a night censors the scripted continuation."""
    night = NIGHTS[day]
    edits = changes(s, day, cut)
    swaps = replacements(s, day, cut)
    stop = min((e["time"] for e in edits + swaps), default=SPAN + 1)
    visible = []

    def event(t, kind, text, approx=False):
        if t <= cut and t < stop:
            visible.append(dict(time=t, kind=kind, text=text, illustration=approx))

    if day == ASK_DAY:
        event(0, "app", "U 打开应用，适合询问上周的折返。", True)
    elif day == REPLY_DAY:
        event(0, "app", "可从原问题补答，未回复仍保留未知。", True)
    else:
        event(0, "play", "电视开播，取暖" + ("仍开。" if night.heating else "已关闭。"))
    if night.off_after is not None:
        event(night.off_after * 60, "self", "U 回到浴室，手动关闭取暖。", day == CONTROL_DAY)
    if day == CONTROL_DAY:
        event(2400, "reopen", "另一位家人重新开启取暖。", True)
        event(3600, "timer", "设备按定时设置关闭取暖。", True)
    if day == 4:
        event(FRIDAY_ASK, "remind", "合成提示已送达，安静观察窗口到此结束。", True)
        event(FRIDAY_REPLY, "request", "U 说忘了关，感谢提醒并请求只关取暖。本次有效。", True)
        event(FRIDAY_OFF, "requested_off", "虚拟设备回报取暖已关，换气保持。", True)
    if day == 6:
        event(SPAN, "untimed", SUNDAY_NOTE, True)
    if day == ASK_DAY:
        event(SPAN, "untimed", "U 随后手动关停，具体时间未知。未回答不代表偏好。", True)
    for e in swaps:
        visible.append(
            dict(
                time=e["time"],
                kind="replace",
                version=e["version"],
                text=f"浴霸更换为第 {e['version']} 台，等待独立新读数。",
                illustration=True,
            )
        )
    for e in edits:
        visible.append(
            dict(
                time=e["time"],
                kind="edit",
                text=e["note"],
                version=e.get("version", version_at(s, day, e["time"])),
                illustration=True,
            )
        )
    return sorted(visible, key=lambda e: (e["time"], e.get("version", 0)))


def summary(s, day, cut):
    events = trace(s, day, cut)
    opening = changes_until(s, day, 0).get("heating", "on" if NIGHTS[day].heating else "off")
    started = {"on": True, "off": False}.get(opening)
    kinds = {e["kind"]: e["time"] for e in events}
    end = kinds.get("self")
    taken = bool("self" in kinds or "untimed" in kinds)
    actual = "remind" if "remind" in kinds else "quiet"
    if "request" in kinds:
        actual = "request"
    if "edit" in kinds or "replace" in kinds:
        actual = "fork"
    return {
        "day": day,
        "on": started,
        "self": taken,
        "timed": end,
        "action": actual,
        "prompted": "request" in kinds,
        "within": end <= 1800 if end is not None else None,
        "opening": start(day),
    }


def diary(s):
    rows = [summary(s, i, at_day(s, i)) for i in range(min(s["day"] + 1, WEEK))]
    return {
        "rows": rows,
        "n": len(rows),
        "on": sum(r["on"] is True for r in rows),
        "known": sum(r["on"] is not None for r in rows),
        "self": sum(r["self"] for r in rows),
        "timed": sum(r["timed"] is not None for r in rows),
        "within": sum(r["within"] is True for r in rows),
        "prompted": sum(r["prompted"] for r in rows),
    }


def controls(s, day, cut):
    values = changes_until(s, day, cut)
    mode = "on" if NIGHTS[day].heating else "off"
    for e in trace(s, day, cut):
        if e["kind"] == "untimed":
            # An overnight note establishes a behaviour, not a reading at this instant.
            mode = "missing"
        elif e["kind"] in MODE_CHANGES:
            mode = "on" if MODE_CHANGES[e["kind"]] else "off"
    return {
        "heating": mode,
        "occupied": "off",
        "water": "off",
        "drying": "off",
        "vent": "on",
        "playing": "on" if day not in (ASK_DAY, REPLY_DAY) else "off",
        "exception": False,
        "paused": False,
        "shared": False,
        "end_age": NIGHTS[day].end_age,
        **values,
    }


@lru_cache(maxsize=1)
def _layout():
    # All simulated heater epochs share immutable ha-dev geometry. No
    # session observations or choices belong in this cache.
    return living_graph(HOME, 1)


@lru_cache(maxsize=MAX_UNITS, typed=True)
def space(version):
    # The appliance slot is stable. A replacement may reuse its entity
    # addresses, but the HA source, registry IDs and measurement chains change.
    graph = _layout()
    source = f"ha/bath-unit-{version}"
    slot = replace(graph.node(HEATER), kind="appliance", name="浴霸")
    unit = Node(source, "ha_device", f"浴霸设备 · 第 {version} 台", BATH)
    nodes = tuple(slot if n.id == HEATER else n for n in graph.nodes) + (unit,)
    links = (*graph.edges, Edge(source, "in", BATH), Edge(source, "measures", HEATER))

    def channel(b):
        if b.node != HEATER:
            return b
        suffix = f"/unit-{version}" if version > 1 else ""
        return replace(b, node=source, target=HEATER, uid=b.uid + suffix, lineage=b.lineage + suffix)

    return replace(
        graph, version=version, nodes=nodes, edges=links, bindings=tuple(map(channel, graph.bindings))
    )


def snapshot(s, day, cut):
    graph = space(version_at(s, day, cut))
    at = start(day) + cut
    if cut < 0:
        # No invented pre-roll of the target. No future events are queried.
        return Snapshot(graph, at, 0, (), ())
    cfg = controls(s, day, cut)
    on = cfg["heating"]
    signals = {
        "media_player.tv": cfg["playing"],
        "binary_sensor.living": "on",
        "binary_sensor.bath": cfg["occupied"],
        "binary_sensor.water": cfg["water"],
        "switch.bath_drying": cfg["drying"],
        "switch.bath_vent": cfg["vent"],
        "switch.bath_heat": on,
        "sensor.bath_rh": max(50, 71 - cut // 135),
        "sensor.bath_t": 24,
    }
    if on in ("on", "off"):
        signals["sensor.independent"] = 1170 if on == "on" else 14
        signals["sensor.bath_power"] = signals["sensor.independent"]
        signals["binary_sensor.bath_panel"] = on
    rows = []
    for entity, v in signals.items():
        if v == "missing":
            continue
        if v == "conflict":
            rows.extend(
                sample(graph, entity, status, at, event=f"{entity}/{at}/{status}")
                for status in (True, False)
            )
        elif v == "stale":
            old = at - 200
            if graph.lookup(entity).target != HEATER or version_at(s, day, cut - 200) == graph.version:
                rows.append(sample(graph, entity, True, old))
        else:
            rows.append(sample(graph, entity, v, at))
    return Snapshot(graph, at, len(rows), tuple(rows), ())


def cut_frame(s, day, cut):
    if cut < 0:
        return frame({})
    snap = snapshot(s, day, cut)
    raw, ages, invalid = observation(snap)
    age = controls(s, day, cut)["end_age"]
    raw.update(
        weekend=day % 7 >= 5,
        late=NIGHTS[day].hour + (NIGHTS[day].minute + cut / 60) / 60,
        end_age=None if age is None else age + cut / 60,
        member_known=s["member"] != "unknown",
        elapsed_play=cut / 60 if raw.get("playing") else None,
    )
    return frame(raw, ages, invalid)


def inputs(s, day, cut):
    version = version_at(s, day, cut)

    def mask_if_replaced(values, i, offset):
        # Legacy saves lack a trustworthy switch time.
        swaps = s.get("replacements")
        legacy = i < day and version > 1 and (not swaps or version < swaps[0]["version"])
        if legacy or version_at(s, i, offset) != version:
            for key in DEVICE_INPUTS:
                values[NAMES.index(key)] = [0.0] * 4
        return values

    history = []
    for i in range(max(0, day - HISTORY), day):
        past = cut_frame(s, i, 0)
        earlier = summary(s, i, SPAN)
        if s["member"] == "U" and earlier["within"] is not None:
            past[NAMES.index("return30")] = [1.0 if earlier["within"] else -1.0, 1.0, 0.0, 0.0]
        history.append(mask_if_replaced(past, i, 0))
    now = [mask_if_replaced(cut_frame(s, day, cut + offset), day, cut + offset) for offset in OFFSETS]
    return sequence(history, now)


def evidence(snap):
    return {key: asdict(snap.fact(*pair)) for key, pair in FACTS.items()}
