"""Cross-check an unaccelerated disposable HA report before making it available in the UI."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .bed_protocol import check_closure, source_digest
from .bed_trial import gate as g
from .bed_trial.receipt import ReceiptOrder, boundary
from .bed_trial.trace import finish, status_at

# Outcomes are test oracles. Displayed values and the four pieces of evidence
# are read from the recording and cross-checked against device observations.
EXPECTED = {
    "comfortable": ["comfort_25", "comfort_26", "comfort_27"],
    "skip": ["hot", "occupied", "unknown", "stale", "unavailable", "missing", "ir_only", "observe"],
    "ask_target": ["ambiguous"],
    "ask_room": ["room"],
    "paused": ["pause"],
    "cancel": ["cancel"],
    "takeover": ["takeover", "after_manual", "manual"],
    "revoke": ["revoke"],
    "revise": ["revise"],
    "rebind": ["rebind"],
    "not_empty": ["after_occupancy"],
    "not_cold": ["after_temperature"],
    "temperature_unknown": ["after_stale"],
    "unit_not_off": ["after_device", "after_offline"],
    "binding_changed": ["after_move", "after_link", "move_return", "model_return"],
    "ambiguous_target": ["after_spare"],
    "out_of_scope": ["scope"],
    "done": ["auto", "confirm"],
    "mismatch": ["wrong"],
    "not_reached": ["cold"],
    "response_unknown": [
        "silent",
        "gateway",
        "temperature_only",
        "foreign_reply",
        "stale_reply",
        "level",
        "late_reply",
    ],
    "room_unknown": ["device_only"],
    "expired": ["timeout"],
    "interrupted": ["restart"],
}


def verify(raw):
    if not __debug__:
        raise RuntimeError("必须启用断言核验实测")
    report = json.loads(raw)
    assert report["sources"] == source_digest(feedback=True)
    assert report["origin"] == "isolated_ha" and report["scope"] == "virtual_mqtt"
    assert not report["real_devices"] and not report["external_messages"] and not report["quick"]
    assert report["loopback_checks"] == ["pending", "stable"]
    assert report["tracking_seconds"] == report["confirm_seconds"] == 60
    assert not any(
        k in raw.lower()
        for k in (b"access_token", b"password", b"authorization", b"friendly_name", b"username")
    )
    cases = report["cases"]
    assert len({c["task"]["id"] for c in cases}) == len(cases)
    by_name = {c["name"]: c for c in cases}
    assert len(by_name) == len(cases) == report["restart"]["tombstones"]
    assert {k: c["result"] for k, c in by_name.items()} == {
        k: v for v, names in EXPECTED.items() for k in names
    }
    count = 0
    for case in cases:
        task = case["task"]["id"]
        assert task == case["grant"]["task"] and case["trigger"] == "explicit"
        assert case["read_at"] <= case["started"] <= case["ended"]
        assert case["started"] == case["grant"]["at"] == case["snapshot"]["timestamp"]
        assert case["started"] + g.WINDOW == case["grant"]["expires"]
        if case["decision"]["plan"]:
            assert case["decision"]["plan"]["expires"] == case["grant"]["expires"]
        assert case["snapshot"]["topology_version"] == case["grant"]["version"]
        issued = [x for x in case["reviews"] if x["result"] == "sent"]
        assert len(issued) == len(case["commands"]) <= 1
        if not issued:
            assert not case["notices"] and not case["events"]
            continue
        count += 1
        check_closure(case)
        assert case["name"] in (
            "auto",
            "confirm",
            "cold",
            "silent",
            "manual",
            "wrong",
            "gateway",
            "temperature_only",
            "foreign_reply",
            "stale_reply",
            "device_only",
            "level",
            "late_reply",
        )
        [cmd] = case["commands"]
        assert cmd["command"] == {"task": task, "mode": "heat", "setpoint": 26}
        assert issued[0]["at"] <= cmd["received"] and cmd["qos"] == 0 and not cmd["retained"]
        assert issued[0]["units"] == [g.AC] and not issued[0]["identity_changed"]
        assert issued[0]["live_binding"] == case["grant"]["version"]
        review = issued[0]
        assert 0 < review["binding_since"] <= case["started"] <= review["at"] < case["grant"]["expires"]
        assert set(review["order"]) == set(g.ORDERED)
        assert set(review["types"]) == set(g.SENSOR_TYPES)
        assert all(x is True for x in review["types"].values())
        for channel, value in ((g.TEMP, "22"), (g.PIR, "off"), (g.AC, "off")):
            reading = review["readings"][channel]
            t = reading["sampled"]
            assert reading["state"] == value
            assert review["binding_since"] <= t <= review["at"] <= t + g.TTL
            assert review["order"][channel] == {"status": "current", "latest": t}
        assert case["decision"]["choice"] in ("ready", "confirm")
        if case["decision"]["choice"] == "confirm":
            [ack] = [s for s in case["controls"] if s["status"] == "confirmed"]
            assert case["started"] <= ack["at"] <= issued[0]["at"] < case["grant"]["expires"]
        assert case["deadline"] == cmd["received"] + 60
        cursor = cmd["received"]
        assert case["events"][0]["kind"] == "command"
        terminal = None
        seen = []
        for event in case["events"]:
            assert cursor <= event["at"] <= case["ended"]
            cursor = event["at"]
            assert event["proof"]["at"] <= cursor
            if event["kind"] == "deadline":
                assert event is case["events"][-1]
            else:
                stopped = boundary(event["proof"], case["grant"], task, cmd, cursor)
                assert stopped == ("takeover" if event["kind"] == "manual" else None)
                assert set(event["states"]) == ({g.AC} if stopped else set(ReceiptOrder.keys))
                assert set(event["proof"]["order"]) == set(event["states"])
            seen.append(event)
            state, source_at = status_at(seen, case["grant"], task, cmd, case["deadline"])
            assert event["source_at"] == source_at
            assert state == event["status"], (task, event["kind"])
            terminal = finish(state, cursor, case["deadline"], terminal)
        assert terminal and terminal["result"] == case["result"]
        assert len(terminal["notices"]) == len(case["notices"]) <= 1
        for expected, actual in zip(terminal["notices"], case["notices"], strict=True):
            assert case["deadline"] <= actual["at"] <= case["ended"]
            assert actual["local_only"] and expected["text"] == actual["text"]
        initial = case["events"][0]["status"]
        assert initial["matched"] is None and initial["ir"] is None and initial["temperature"] is None
    assert count == report["count"] == 13 and report["restart"]["old_replayed"] == 0
    assert len(by_name["scope"]["reader_denials"]) == 2
    assert len(by_name["scope"]["mutated_fields"]) == len(by_name["scope"]["reviews"]) == 13
    assert all(row["result"] == "out_of_scope" for row in by_name["scope"]["reviews"])
    timeout = by_name["timeout"]
    assert (
        timeout["ended"] >= timeout["controls"][-1]["at"] >= timeout["grant"]["expires"]
        and timeout["controls"][-1]["at"] - timeout["read_at"] >= g.WINDOW
        and timeout["controls"][-1]["status"] == "unavailable"
        and timeout["reviews"][-1]["result"] == "expired"
    )
    for key in ("move_return", "model_return"):
        entry = by_name[key]
        review = entry["reviews"][0]
        assert review["live_binding"] > entry["grant"]["version"]
        assert entry["started"] <= review["binding_since"] <= review["at"]
        assert set(review["order"]) == set(g.ORDERED)
        assert all(x == {"status": "previous_binding"} for x in review["order"].values())
        assert "readings" not in review
    assert [r["result"] for r in by_name["auto"]["reviews"][:4]].count("duplicate") == 3
    assert by_name["auto"]["snapshot"]["temperature"]["value"] == 22
    assert by_name["auto"]["snapshot"]["occupied"]["value"] is False

    def end(key):
        return by_name[key]["events"][-1]["status"]

    assert end("gateway")["ir"] == "transmitted_only" and end("gateway")["matched"] is None
    assert end("temperature_only")["reached"] and end("temperature_only")["matched"] is None
    assert end("cold")["matched"] and not end("cold")["reached"]
    assert end("manual")["device"]["manual"]
    assert end("wrong")["matched"] is False
    assert end("device_only")["matched"] and end("device_only")["reached"] is None
    assert end("level")["ir"] == "output_level_only" and end("level")["device"] is None
    late = by_name["late_reply"]
    event = late["events"][-1]
    assert event["source_at"] < late["deadline"] < event["at"]
    assert [c["name"] for c in cases if "bench_late" in c] == ["late_reply"]
    bench = late["bench_late"]
    assert set(bench) == {g.AC, g.TEMP}
    for key in (g.AC, g.TEMP):
        r = bench[key]
        assert set(r) == {"state", "seen", "sampled"}
        assert late["deadline"] < r["sampled"] <= r["seen"] <= event["at"]
    assert bench[g.AC]["state"] == "heat" and float(bench[g.TEMP]["state"]) == 26
    assert event["status"]["device"] is None and event["status"]["reached"] is None
    return {
        "core": report["core"],
        "cases": len(cases),
        "issued": count,
        "local_only": sum(len(c["notices"]) for c in cases),
        "restart": report["restart"]["old_replayed"],
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("report", type=Path)
    print(json.dumps(verify(p.parse_args().report.read_bytes()), ensure_ascii=False, indent=2))
