"""Consistency and data-minimization checks on the complete native CYD lab trace."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from .cyd_host import COMPONENT_SHA, FIRMWARE_SHA, HEADERS_SHA, SOURCES, SUBMODULE

STEPS = (
    "waiting",
    "ready",
    "led",
    "ir",
    "reconfiguring",
    "moved",
    "returned",
    "invalid",
    "corrected",
    "timeout",
    "late",
    "offline",
    "online",
    "old_session",
    "stale",
    "fresh",
    "broker_down",
    "broker_up",
    "booting",
    "booted",
    "retained",
    "restored",
)
FRAME = "seq held retained release "
REPORT = FRAME + "room indicator revision uptime_ms"
ROUTE = "session qos retained "
EVENTS = {
    "controller": ROUTE + "seq",
    "config": ROUTE + "room revision",
    "cmd": ROUTE + "command seq revision action",
    "hello": REPORT,
    "state": REPORT,
    "ack": FRAME + "command result error level ir leds",
    "config_ack": FRAME + "revision error",
    "read": "label area registry states",
    "inventory": "profiles signals first room online ready ir_raw_send ir_parsed_send ir_send",
    "service": "op outcome elapsed",
    "observed": "uptime_ms",
    "availability": "online",
    **dict.fromkeys(("broker_stop", "broker_start", "reboot", "core_stop", "subscribed"), ""),
}
FIELDS = "online ready led firmware status transport result capture slot signal".split()


def index(events):
    """Only allow projected evidence. No raw MQTT packets, IP addresses or HA IDs."""
    groups = {k: [] for k in EVENTS}
    previous = 0
    for i, e in enumerate(events):
        kind = e["kind"]
        assert set(e) == set(EVENTS[kind].split()) | {"boot", "kind", "t"}
        assert type(e["boot"]) is int and e["boot"] in (1, 2)
        assert math.isfinite(e["t"]) and previous <= e["t"]
        previous = e["t"]
        if kind == "read":
            assert set(e["states"]) == set(FIELDS) and e["registry"] == 17
        if "qos" in e:
            assert e["qos"] == 1 and e["retained"] is False
        groups[kind].append((i, e))
    assert tuple(e["label"] for i, e in groups["read"]) == STEPS
    return groups


def verify(raw):
    if not __debug__:
        raise RuntimeError("必须启用断言复验")
    r = json.loads(raw)
    assert set(r) == set(
        "version core mode events loopback sources python observations simulated messages physical".split()
    )
    assert r["version"] == 1 and r["mode"] == "full" and r["core"] == "2026.12.2"
    assert r["physical"] is False and r["simulated"] is True
    assert r["observations"] == "system-read-only" and r["loopback"] == ["pending", "stable"]
    assert r["sources"] == dict(
        component=COMPONENT_SHA,
        firmware=FIRMWARE_SHA,
        arduino_json=HEADERS_SHA,
        submodule=SUBMODULE,
        compiled=list(SOURCES),
    )
    assert not any(
        word in raw.lower()
        for word in (
            b"password",
            b"token",
            b"controller_id",
            b"gateway_id",
            b"boot_id",
            b"session_id",
            b"topic",
            b"command_id",
            b"parameters",
            b"entity_id",
            b"payload",
            b"waveform",
        )
    )
    events = r["events"]
    by = index(events)

    def rows(kind):
        return [x for i, x in by[kind]]

    def one(kind):
        [pair] = by[kind]
        return pair[0]

    def between(a, b):
        return events[where[a] + 1 : where[b]]

    reads = rows("read")
    where = {x["label"]: i for i, x in by["read"]}
    state = {x["label"]: x["states"] for x in reads}
    inactive = {"offline", "stale", "broker_down", "retained"}
    waiting = {"waiting", "reconfiguring", "invalid", "booting"}
    colors = dict.fromkeys(STEPS, "green")
    colors.update(
        ready="off",
        online="blue",
        old_session="blue",
        fresh="blue",
        broker_up="blue",
        booted="off",
        restored="off",
    )
    for i, step in enumerate(STEPS):
        s = state[step]
        online = step not in inactive
        ready = online and step not in waiting
        assert s["online"] == ("on" if online else "off")
        assert s["ready"] == ("on" if ready else "off")
        assert s["status"] == (
            "ROOM_TOO_LONG" if step == "invalid" else ("ready" if ready else "waiting")
        )
        assert s["led"] == (colors[step] if ready else "unavailable")
        assert s["firmware"] == ("0.3.2" if online else "unavailable")
        assert s["transport"] == ("lab_plain" if online else "unavailable")
        if ready:
            assert s["slot"] == ("3" if step == "broker_up" else "1") and s["capture"] == "off"
            assert s["signal"] == "unknown"
        else:
            assert all(s[k] in ("unavailable", None) for k in ("slot", "capture", "signal"))
        expected = "none"
        if step == "led":
            expected = "output_level_only"
        elif STEPS.index("ir") <= i <= STEPS.index("corrected"):
            expected = "transmitted_only"
        elif STEPS.index("timeout") <= i <= STEPS.index("booted"):
            expected = "RESULT_UNKNOWN"
        assert s["result"] == expected
        area = (
            "书房"
            if step in {"reconfiguring", "moved"}
            else ("临" * 11 if step == "invalid" else "主卧")
        )
        assert reads[i]["area"] == area

    # A registry transition and reception on the MQTT worker may race. Both
    # must happen before release, and the released frame must precede readiness.
    paused = (("waiting", "ready"), ("reconfiguring", "moved"), ("booting", "booted"))
    for a, b in paused:
        cleared = [(i, x) for i, x in by["config_ack"] if where[a] < i < where[b] and x["release"]]
        assert cleared
        for i, ack in cleared:
            request = next(
                (
                    x
                    for j, x in reversed(by["config"])
                    if j < i and x["boot"] == ack["boot"] and x["revision"] == ack["revision"]
                ),
                None,
            )
            assert request and request["room"] == events[where[a]]["area"]
            assert not ack["held"] and not ack["error"]
    for i, frame in by["config_ack"]:
        if frame["release"]:
            assert any(where[a] < i < where[b] for a, b in paused)
            continue
        request = next((x for j, x in reversed(by["config"]) if j < i), None)
        assert request and frame["boot"] == request["boot"] and frame["revision"] == request["revision"]
        assert not frame["error"]
        if frame["held"]:
            assert any(
                j > i and x["release"] and x["boot"] == frame["boot"] and x["seq"] == frame["seq"]
                for j, x in by["config_ack"]
            )

    catalogue = events[one("inventory")]
    assert where["ready"] < one("inventory") < by["cmd"][0][0]
    assert catalogue["profiles"] == 8901 and catalogue["signals"] == 301915 and catalogue["first"] > 0
    assert all(
        catalogue[k] is True for k in ("ir_raw_send", "ir_parsed_send", "ir_send", "online", "ready")
    )
    assert [x["action"] for x in rows("cmd")] == [
        "set_indicator",
        "ir.send_parsed",
        "ir.send_parsed",
        "set_indicator",
        "ir.slot.select",
    ]
    assert [x["command"] for x in rows("cmd")] == list(range(1, 6))
    assert [(x["op"], x["outcome"]) for x in rows("service")] == [
        ("ir", "blocked"),
        ("green", "completed"),
        ("ir", "completed"),
        ("ir", "blocked"),
        ("ir", "unknown"),
        ("blue", "unknown"),
        ("ir", "blocked"),
        ("ir", "blocked"),
        ("slot", "unknown"),
    ]
    # This harness has exactly one outstanding operation. A denied service must
    # have no associated publication, even when another operation succeeds later.
    previous = -1
    for stop, operation in by["service"]:
        assert math.isfinite(operation["elapsed"]) and 0 <= operation["elapsed"] <= operation["t"]
        issued = [x for i, x in by["cmd"] if previous < i < stop]
        if operation["outcome"] == "blocked":
            assert not issued
        else:
            [sent] = issued
            assert sent["action"] == {"ir": "ir.send_parsed", "slot": "ir.slot.select"}.get(
                operation["op"], "set_indicator"
            )
        previous = stop
    assert rows("service")[4]["elapsed"] >= 5
    assert all(0 <= x["elapsed"] < 5 for x in rows("service") if x["op"] in ("blue", "slot"))
    pairs = [(i, x) for i, x in by["ack"] if not x["release"]]
    assert [(x["command"], x["leds"], x["ir"]) for _, x in pairs] == [
        (1, 1, 0),
        (2, 1, 1),
        (3, 1, 2),
        (4, 2, 2),
        (5, 2, 2),
    ]
    assert [x["command"] for x in rows("ack") if x["release"]] == [3, 4]
    for (start, command), (ack, reply) in zip(by["cmd"], pairs, strict=True):
        assert command["boot"] == reply["boot"] == 1 and start < ack < one("broker_stop")
        assert reply["result"] == "executed" and not reply["error"]
        assert reply["held"] is (reply["command"] >= 3)
        assert reply["level"] == (
            "transmitted_only" if command["action"] == "ir.send_parsed" else "output_level_only"
        )
        pos, config = next((i, x) for i, x in reversed(by["config"]) if i < start)
        assert config["session"] == command["session"] and config["revision"] == command["revision"]
        assert config["room"] == "主卧"
        assert any(
            pos < i < start
            and x["boot"] == command["boot"] == config["boot"]
            and x["revision"] == command["revision"]
            and not x["held"]
            and not x["error"]
            for i, x in by["config_ack"]
        )

    for kind in ("ack", "state", "config_ack"):
        for i, frame in by[kind]:
            if frame["release"]:
                original = frame | dict(held=True, release=False)
                candidates = [
                    earlier
                    for pos, earlier in by[kind]
                    if pos < i and earlier["boot"] == frame["boot"] and earlier["seq"] == frame["seq"]
                ]
                [match] = candidates
                assert match == original | dict(t=match["t"])
    assert len(by["observed"]) == 2
    for a, b, cmd in [("timeout", "late", 3), ("online", "old_session", 4)]:
        section = between(a, b)
        [late] = [e for e in section if e["kind"] == "ack" and e["release"]]
        assert not late["held"] and late["command"] == cmd
        [observation] = [e for e in section if e["kind"] == "observed"]
        assert any(
            e["kind"] == "hello"
            and e["seq"] > late["seq"]
            and e["uptime_ms"] == observation["uptime_ms"]
            and late["t"] <= e["t"] <= observation["t"]
            for e in section
        )
    assert [x["online"] for x in rows("availability")] == [False, True]
    last = next(x for x in reversed(events[: where["stale"]]) if x["kind"] in {"hello", "state"})
    silent = events[where["stale"]]["t"] - last["t"]
    assert silent >= 30
    assert (
        where["fresh"]
        < one("broker_stop")
        < where["broker_down"]
        < one("broker_start")
        < where["broker_up"]
    )
    assert where["broker_up"] < one("reboot") < where["booting"] < where["booted"] < one("core_stop")
    [retained] = [i for i, x in by["hello"] if x["retained"]]
    assert one("core_stop") < retained < one("subscribed") < where["retained"] < where["restored"]
    assert not any(e["kind"] == "config" for e in events[one("core_stop") : where["retained"]])
    assert any(e["kind"] == "hello" and not e["retained"] for e in between("retained", "restored"))
    return dict(
        steps=len(reads),
        commands=len(by["cmd"]),
        blocked=sum(e["outcome"] == "blocked" for e in rows("service")),
        unknown=sum(e["outcome"] == "unknown" for e in rows("service")),
        timeout=rows("service")[4]["elapsed"],
        silent=round(silent, 6),
        after_restart=sum(i > one("reboot") for i, _ in by["cmd"]),
        leds=pairs[-1][1]["leds"],
        ir=pairs[-1][1]["ir"],
        sha256=hashlib.sha256(raw).hexdigest(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.report.read_bytes()), indent=2))
