"""Recompute visible snapshots, outcome and notice counts from an isolated receipt log."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from . import feedback_protocol as p
from .bed_protocol import check_closure, source_digest
from .bed_trial import gate as g
from .bed_trial.receipt import FIELDS, ReceiptOrder
from .bed_trial.trace import finish, status_at
from .verify_order import exact, keys, num, stamp


def check_snapshot(row, review):
    grant, snapshot = row["grant"], row["snapshot"]
    keys(
        snapshot,
        "timestamp comfort home topology_version temperature occupied mode permission paused targets",
    )
    exact(
        snapshot,
        timestamp=grant["at"],
        home=g.FIXTURE,
        comfort=[25, 27],
        paused=False,
        topology_version=grant["version"],
    )
    target = "ha/" + grant["ids"][g.AC]
    [unit] = snapshot["targets"]
    exact(
        unit,
        verified=True,
        online=True,
        derived=False,
        node=target,
        uid=grant["registry"][g.AC][2],
        entity=g.AC,
        actions=["set_heat"],
        verifies=["mode", "setpoint"],
    )
    permitted = {
        k: v for k, v in row["decision"]["plan"].items() if k not in ("task_id", "grant_revision")
    }
    permitted["revision"] = grant["revision"]
    assert g.same_scope(snapshot["permission"], permitted)
    for k, field, raw, value in (
        (g.TEMP, "temperature", "22", 22.0),
        (g.PIR, "occupied", "off", False),
        (g.AC, "mode", "off", "off"),
    ):
        unit = "°C" if k == g.TEMP else None
        fact = snapshot[field]
        keys(fact, "value validity evidence unit")
        exact(fact, value=value, validity="valid", unit=unit)
        [e] = fact["evidence"]
        keys(
            e,
            "event_id home version entity registry value occurred_at received_at available_at observed_at unit quality attribute baseline source_ref lineage validity ttl feature_key object_id duplicate",
        )
        exact(
            e,
            home=g.FIXTURE,
            entity=k,
            registry=grant["registry"][k],
            value=raw,
            feature_key=field,
            unit=unit,
            quality="valid",
            validity="valid",
            duplicate=False,
            baseline=True,
            attribute="state",
            ttl=g.TTL,
            source_ref="ha/" + grant["ids"][k],
            version=grant["version"],
            object_id=target if k == g.AC else g.ROOM,
            lineage="mqtt/" + grant["registry"][k][2],
        )
        assert re.fullmatch(grant["registry"][k][2] + r"/[0-9]+/state", e["event_id"])
        assert (
            review["binding_since"]
            <= stamp(e["observed_at"])
            <= stamp(e["occurred_at"])
            <= stamp(e["received_at"])
        )
        assert e["received_at"] == stamp(e["available_at"]) == row["read_at"] <= grant["at"]
        assert e["observed_at"] == review["readings"][k]["sampled"]


def check_scope(row, index, condition, channel, previous):
    name = p.label(condition, channel)
    task = f"B{index + 1:03d}"
    expected = "trigger task grant snapshot decision started read_at reviews controls events commands notices name deadline condition channel cross_task result ended closure"
    if not index:
        expected += " reader"
    if p.terminal(condition, channel) in ("room_unknown", "response_unknown"):
        expected += " health_reads"
    keys(row, expected)
    exact(
        row,
        name=name,
        condition=condition,
        channel=channel,
        trigger="explicit",
        cross_task={"result": "not_current"},
    )
    assert row["task"] == dict(id=task, member="U", room=g.ROOM)
    if not index:
        assert row["reader"] in ("unauthorized", "not_owner")
    else:
        assert "reader" not in row
    grant = row["grant"]
    keys(grant, "task at expires mode ids registry result revision version")
    exact(grant, task=task, mode="auto", result="armed", revision=index + 1)
    assert set(grant["ids"]) == set(grant["registry"]) == set(g.REQUIRED)
    assert len(set(grant["ids"].values())) == len(g.REQUIRED)
    for k, identifier in grant["ids"].items():
        assert re.fullmatch("[a-f0-9]{32}", identifier)
        reg = grant["registry"][k]
        assert len(reg) == 3 and reg[:2] == [k.split(".")[0], "mqtt"]
        assert re.fullmatch("trial_[a-f0-9]{24}_" + g.TAGS[k], reg[2])
    assert num(grant["version"]) == row["snapshot"]["topology_version"]
    keys(row["decision"], "choice reason plan")
    assert row["decision"]["choice"] == "ready"
    assert previous <= stamp(row["read_at"]) <= stamp(row["started"]) == grant["at"]
    assert grant["at"] + g.WINDOW == grant["expires"]
    assert g.same_scope(row["decision"]["plan"], g.expected(grant, grant["registry"][g.AC][2][6:30]))
    assert len(row["commands"]) == 1 and len(row["reviews"]) == 2
    cmd = row["commands"][0]
    keys(cmd, "command received retained qos")
    exact(cmd, retained=False, qos=0)
    keys(cmd["command"], "task mode setpoint")
    exact(cmd["command"], task=task, mode="heat", setpoint=26)
    a, b = row["reviews"]
    keys(a, "result at identity_changed live_binding order types binding_since units readings")
    check_snapshot(row, a)
    assert set(a["order"]) == set(g.ORDERED) and set(a["types"]) == set(g.SENSOR_TYPES)
    assert set(a["readings"]) == set(g.REQUIRED)
    exact(a, result="sent", identity_changed=False, units=[g.AC], live_binding=grant["version"])
    assert grant["at"] <= stamp(a["at"]) <= stamp(cmd["received"]) < grant["expires"]
    for k in g.REQUIRED:
        keys(a["readings"][k], "state sampled")
        sample = stamp(a["readings"][k]["sampled"])
        if k == g.IR:
            assert a["readings"][k]["state"] == "idle"
            assert a["binding_since"] <= sample <= a["at"]
            continue
        assert stamp(a["binding_since"]) <= sample <= a["at"] <= sample + g.TTL
        assert a["order"][k] == {"latest": sample, "status": "current"}
    assert row["deadline"] == cmd["received"] + p.WINDOW
    assert a["readings"][g.PIR]["state"] == "off" and a["readings"][g.AC]["state"] == "off"
    assert float(a["readings"][g.TEMP]["state"]) == 22 and all(
        a["types"][k] is True for k in g.SENSOR_TYPES
    )
    why = p.terminal(condition, channel)
    exact(b, result=why if condition in p.CONTROLS else "duplicate")
    keys(b, "result at")
    assert cmd["received"] < stamp(b["at"]) <= stamp(row["ended"])
    actions = []
    if condition in p.CONTROLS[1:]:
        actions.append((condition, condition))
    if condition == "pause":
        actions.append(("resume", "resumed"))
    if condition == "revoke":
        actions.append(("takeover", "revoke"))
    actions.append(("begin", "already_started"))
    assert [(x["op"], x["status"]) for x in row["controls"]] == actions
    at = cmd["received"]
    for x in row["controls"]:
        keys(x, "op status at")
        assert at <= stamp(x["at"]) <= row["ended"]
        at = x["at"]
    return grant, cmd


def check_states(row, event, book):
    proof = event["proof"]
    grant = row["grant"]
    seen = event["states"]
    keys(
        proof,
        "task revision version at stopped consumed live_binding identity_changed binding_since order",
    )
    exact(proof, task=grant["task"], consumed=True)
    assert stamp(proof["at"]) <= stamp(event["at"])
    end = event["kind"] == "after"
    condition = row["condition"]
    if end and condition in p.CONTROLS:
        exact(
            proof,
            stopped=p.terminal(condition, None),
            revision=grant["revision"] + (condition == "revise"),
            version=grant["version"] + (condition == "rebind"),
            live_binding=None,
            identity_changed=None,
            binding_since=None,
        )
        assert not seen and not proof["order"]
        return
    exact(proof, stopped=None, version=grant["version"], revision=grant["revision"])
    if end and condition in ("move", "return"):
        exact(
            proof,
            identity_changed=condition == "move",
            live_binding=grant["version"] + (2 if condition == "return" else 1),
        )
        assert row["commands"][0]["received"] <= stamp(proof["binding_since"]) <= proof["at"]
        assert not seen and not proof["order"]
        return
    exact(proof, identity_changed=False, live_binding=grant["version"], binding_since=book.since)
    assert set(seen) == set(ReceiptOrder.keys)
    for key, state in seen.items():
        keys(state, "state device registry verified native_class class_override attributes")
        exact(state, device=grant["ids"][key], verified=True, registry=grant["registry"][key])
        a = state["attributes"]
        assert set(a) <= set(FIELDS) and num(a["serial"]) > 0
        assert book.since <= stamp(a["sampled"]) <= stamp(a["reported"]) <= proof["at"]
        assert g.trusted_state(state, proof["at"])
        assert ReceiptOrder.agrees(key, state, ReceiptOrder.claim(key, a))
        if key == g.TEMP:
            assert g.matches_sensor(key, state) and a["unit_of_measurement"] == "°C"
        if key == g.AC:
            assert a["temperature_unit"] == "°C"
        book.observe(key, a, a["reported"])
    assert book.check(seen) == proof["order"]


def check_challenge(row, condition, channel):
    events = {e["kind"]: e for e in row["events"]}
    after = events["after"]
    key = p.CHANNELS.get(channel)
    if condition in p.CONTROLS or condition in ("move", "return"):
        assert after["status"]["stopped"] == row["result"]
        assert all(
            after["status"][k] is None for k in ("device", "ir", "temperature", "matched", "reached")
        )
        return
    raw = after["states"]
    check = {"temp": "reached", "unit": "matched", "ir": "ir"}
    hold_ir = channel == "ir" and condition in ("fresh", "cause")
    for label, k in p.CHANNELS.items():
        attrs = raw[k]["attributes"]
        if hold_ir and k == g.TEMP:
            assert attrs["sampled"] < row["commands"][0]["received"]
            assert after["status"]["reached"] is None
            continue
        assert attrs["sampled"] > row["commands"][0]["received"]
        assert attrs["cause"] == ("independent" if k == g.TEMP else row["task"]["id"])
        if k == g.TEMP:
            assert float(raw[k]["state"]) == 26
        elif k == g.AC:
            assert raw[k]["state"] == "heat" and attrs["temperature"] == 26
        else:
            assert raw[k]["state"] == "transmitted_only"
        if k != key or condition == "echo":
            assert after["status"][check[label]]
    if condition not in p.ARRIVALS:
        return
    prior = events["precursor"]["states"][key]
    pa = prior["attributes"]
    att = raw[key]["attributes"]
    old = pa["sampled"]
    assert row["commands"][0]["received"] < old <= pa["reported"] <= events["precursor"]["at"]
    assert pa["serial"] < att["serial"] and pa["reported"] < att["reported"]
    if condition == "late":
        assert att["sampled"] < old
    else:
        assert att["sampled"] == old
    if condition == "echo":
        assert ReceiptOrder.claim(key, pa) == ReceiptOrder.claim(key, att)
    elif condition == "cause":
        assert ReceiptOrder.claim(key, pa)[0] == ReceiptOrder.claim(key, att)[0]
        assert pa["cause"] == "B000"
    else:
        assert ReceiptOrder.claim(key, pa)[0] != ReceiptOrder.claim(key, att)[0]
    expected = {"late": "late", "echo": "current"}.get(condition, "conflict")
    assert after["proof"]["order"][key] == dict(status=expected, latest=old)
    if condition != "echo":
        assert after["status"][check[channel]] is None
    if condition in ("fresh", "cause"):
        fresh = events["new_sample"]
        new = fresh["states"][key]["attributes"]
        assert att["serial"] < new["serial"] and after["at"] <= new["sampled"]
        assert fresh["proof"]["order"][key]["status"] == "current"
        assert fresh["status"][check[channel]]
        assert fresh["status"]["reached"] and fresh["status"]["matched"]
    if "deadline" in events:
        last = events["deadline"]
        assert last["source_at"] == after["at"] < row["deadline"] <= last["at"]
        assert last["status"] == after["status"]


def check_case(row, index, condition, channel, previous):
    grant, cmd = check_scope(row, index, condition, channel, previous)
    check_closure(row)
    expected = ["command"]
    if condition in p.ARRIVALS:
        expected.append("precursor")
    expected.append("after")
    if condition in ("fresh", "cause"):
        expected.append("new_sample")
    if p.terminal(condition, channel) in ("room_unknown", "response_unknown"):
        expected.append("deadline")
        assert num(row["health_reads"]) >= 5
    assert [e["kind"] for e in row["events"]] == expected
    cursor = cmd["received"]
    prefix = []
    result = None
    book = ReceiptOrder(row["reviews"][0]["binding_since"])
    for event in row["events"]:
        keys(event, "kind at states proof status source_at")
        assert result is None
        assert cursor <= stamp(event["proof"]["at"]) <= stamp(event["at"]) <= row["reviews"][1]["at"]
        cursor = event["at"]
        if event["kind"] != "deadline":
            check_states(row, event, book)
        prefix.append(event)
        state, cut = status_at(prefix, grant, grant["task"], cmd, row["deadline"])
        assert cut == event["source_at"] and state == event["status"]
        if event["kind"] == "command":
            assert state == dict(
                command=True, ir=None, matched=None, device=None, reached=None, temperature=None
            )
        result = finish(state, cursor, row["deadline"], result)
    assert result is not None
    assert result["result"] == row["result"] == p.terminal(condition, channel)
    assert result["notices"] == row["notices"]
    assert len(result["notices"]) == int("deadline" in expected)
    assert all(n["local_only"] is True and n["at"] >= row["deadline"] for n in row["notices"])
    check_challenge(row, condition, channel)
    return row["ended"]


def verify(raw, *, pilot=False):
    if not __debug__:
        raise RuntimeError("核验记录须启用断言")
    data = json.loads(raw)
    keys(
        data,
        "schema origin scope role pilot sources core python loopback real_devices external_messages seconds optional_errors cases commands",
    )
    exact(
        data,
        schema=p.VERSION,
        origin="isolated_ha",
        scope="virtual_mqtt",
        role="test_owner",
        pilot=pilot,
        sources=source_digest(feedback=True),
        loopback=["pending"],
        real_devices=0,
        external_messages=0,
        seconds=p.WINDOW,
    )
    for k in ("core", "python"):
        assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", data[k])
    assert all(re.fullmatch(r"homeassistant\.[a-z_.]+", v) for v in data["optional_errors"])
    assert not any(
        k in raw.lower()
        for k in (b"password", b"access_token", b"username", b"authorization", b"friendly_name")
    )
    records = data["cases"]
    assert len(records) == len(p.trials(pilot)) == num(data["commands"])
    at = 0
    counts = Counter()
    for i, (condition, channel) in enumerate(p.trials(pilot)):
        r = records[i]
        at = check_case(r, i, condition, channel, at)
        assert r["grant"]["ids"] == records[0]["grant"]["ids"]
        assert r["grant"]["registry"] == records[0]["grant"]["registry"]
        counts[r["result"]] += 1
    return dict(
        cases=len(records),
        outcomes=counts,
        commands=data["commands"],
        additional=sum(len(r["commands"]) - 1 for r in records),
        notices=sum(len(r["notices"]) for r in records),
        stopped_early=sum(not any(e["states"] for e in r["events"][1:]) for r in records),
        closed_by_timer=sum(r["events"][-1]["kind"] == "deadline" for r in records),
        closed_to_repeat=sum(r["closure"]["after"] == {"result": "not_current"} for r in records),
        digest=hashlib.sha256(raw).hexdigest(),
    )


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("report", type=Path)
    cli.add_argument("--pilot", action="store_true")
    args = cli.parse_args()
    print(json.dumps(verify(args.report.read_bytes(), pilot=args.pilot), indent=2))


if __name__ == "__main__":
    main()
