"""Recompute each disposable sensor cut without HA, a broker or a decision model."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from omni.world import BATH, normalize

from .virtual_signals import CHANNELS, HUM, WATER

ORDER = {
    "hands": "baseline occupied water humidity water occupied humidity",
    "lamp": "check light light",
    "kitchen": "check excluded excluded",
    "steam": "check occupied water humidity humidity humidity humidity humidity water occupied humidity",
    "gap": "check disconnected resync water humidity occupied occupied light light",
    "moved": "check moved excluded returned water occupied occupied light light humidity",
    "explicit": "check occupied water humidity explicit sent duplicate",
    "takeover": "takeover water water humidity repeat water occupied",
}
STEPS = [(group, step) for group, steps in ORDER.items() for step in steps.split()]


def schema(row, names):
    assert type(row) is dict and set(row) == set(names.split()), "意外字段或缺少必需字段"


def exact(record, **expected):
    return record == expected and all(type(record[k]) is type(v) for k, v in expected.items())


def whole(x):
    return type(x) is int and x >= 0


def stamp(x):
    return type(x) in (int, float) and math.isfinite(x) and x > 0


def check_epochs(data):
    versions = data["epochs"]
    assert len(versions) == 4
    nodes, registries = {}, {}
    pings = 0
    end = 0
    event_counts = Counter(e["version"] for e in data["events"])
    for ver, epoch in enumerate(versions, 1):
        schema(
            epoch, "version since end bound requested pings outdated extra duplicate_checks repeated"
        )
        assert whole(epoch["version"]) and epoch["version"] == ver
        assert stamp(epoch["since"]) and stamp(epoch["end"]) and end < epoch["since"] < epoch["end"]
        end = epoch["end"]
        wanted = set(CHANNELS) - ({WATER} if ver == 3 else set())
        assert epoch["requested"] == sorted(wanted)
        assert len(epoch["bound"]) == len(wanted)
        assert {b["entity"] for b in epoch["bound"]} == wanted
        assert all(
            whole(epoch[k]) for k in ("pings", "outdated", "extra", "duplicate_checks", "repeated")
        )
        assert epoch["duplicate_checks"] == event_counts[ver]
        assert not epoch["extra"] and epoch["outdated"] == (0 if ver == 1 else len(wanted))
        pings += epoch["pings"]
        for b in epoch["bound"]:
            schema(b, "node registry room entity feature unit platform ttl")
            key = b["entity"]
            assert b["feature"] == CHANNELS[key] and b["room"] == BATH and b["platform"] == "mqtt"
            assert b["unit"] == ("%" if key == HUM else None) and whole(b["ttl"]) and b["ttl"] == 120
            for k, seen in (("node", nodes), ("registry", registries)):
                assert re.fullmatch("[0-9a-f]{64}", b[k]) and seen.setdefault(key, b[k]) == b[k]
    assert len(set(nodes.values())) == len(set(registries.values())) == len(CHANNELS)
    assert pings >= 3 and exact(data["client_methods"], subscribe_entities=len(versions), ping=pings)
    return versions


def check_samples(events, epochs):
    seen = set()
    previous = 0
    for i, e in enumerate(events):
        schema(
            e,
            "version entity state quality unit observed occurred received accepted available event baseline",
        )
        key = e["entity"]
        assert whole(e["version"]) and 1 <= e["version"] <= 4
        ep = epochs[e["version"] - 1]
        assert key in ep["requested"]
        times = [e[k] for k in ("observed", "occurred", "received", "accepted", "available")]
        assert all(map(stamp, times)) and times == sorted(times)
        assert ep["since"] <= times[0] and previous <= times[-1] <= ep["end"]
        previous = times[-1]
        fingerprint = hashlib.sha256(f"{key}/{e['occurred']:.6f}".encode()).hexdigest()
        assert fingerprint == e["event"] and fingerprint not in seen
        seen.add(fingerprint)
        assert e["baseline"] is (i < len(CHANNELS))
        assert e["quality"] == "valid" and e["unit"] == ("%" if key == HUM else None)
        if key == HUM:
            assert re.fullmatch(r"[0-9]{1,3}(?:\.0)?", e["state"])
        else:
            assert e["state"] in ("on", "off")
        normalize(CHANNELS[key], e["state"], e["unit"])
    assert {e["entity"] for e in events if e["baseline"]} == set(CHANNELS)


def check_gaps(cut, epochs):
    count = cut["version"] - 1 + int(cut["action"] == "disconnected")
    assert len(cut["gaps"]) == count
    for i, g in enumerate(cut["gaps"]):
        schema(g, "from until count reason")
        assert whole(g["count"]) and g["count"] == 1
        assert g["reason"] == ("identity" if i else "disconnect")
        assert stamp(g["from"]) and stamp(g["until"])
        assert epochs[i]["end"] <= g["from"] <= g["until"] <= min(epochs[i + 1]["since"], cut["at"])


def reconstruct(cut, events):
    """Independent replay based on observable times. Never consume a saved answer."""
    at = cut["at"]
    rows = [e for e in events if e["version"] == cut["version"] and e["available"] <= at]
    computed = {}
    for entity, feature in CHANNELS.items():
        relevant = [e for e in rows if e["entity"] == entity]
        value, status, ids = None, "missing", []
        if relevant:
            obs = max(relevant, key=lambda r: (r["observed"], r["occurred"], r["received"]))
            ids = [obs["event"]]
            if at - obs["observed"] > 120:
                status = "stale"
            elif any(g["until"] >= obs["observed"] for g in cut["gaps"]):
                status = "gap"
            else:
                value, _ = normalize(feature, obs["state"], obs["unit"])
                status = "valid"
        computed[feature] = dict(value=value, validity=status, events=ids)
    return computed


def counter(audit, since, expected):
    schema(audit, "tasks commands at")
    assert whole(audit["tasks"]) and whole(audit["commands"])
    assert stamp(audit["at"]) and since <= audit["at"]
    assert (audit["tasks"], audit["commands"]) == expected


def proof(cut, previous):
    data = cut["proof"]
    step = cut["action"]
    if step == "excluded":
        assert exact(data, fixture_verified=True, reader_pong=True)
    elif step == "explicit":
        schema(data, "task action permission temperature occupied mode planned_at setpoint version")
        assert data["task"] == "B001" and data["action"] == "set_heat" and data["permission"] == "auto"
        assert data["temperature"] == 22 and data["occupied"] is False and data["mode"] == "off"
        assert (
            whole(data["setpoint"])
            and data["setpoint"] == 26
            and whole(data["version"])
            and data["version"] > 0
        )
        assert previous <= data["planned_at"] <= cut["at"]
    elif step == "sent":
        schema(data, "reviewed command received retained qos")
        assert exact(data["command"], task="B001", mode="heat", setpoint=26)
        assert previous <= data["reviewed"] <= data["received"] <= cut["at"]
        assert data["retained"] is False and whole(data["qos"]) and not data["qos"]
    elif step == "duplicate":
        assert data == dict(result="duplicate")
    elif step == "takeover":
        schema(data, "mode cause sampled result")
        assert data["mode"] == "off" and data["cause"] == "manual" and data["result"] == "takeover"
        assert previous <= data["sampled"] <= cut["at"]
    elif step == "repeat":
        assert data == dict(begin="already_started", review="takeover")
    else:
        assert data is None


def check_cuts(data, epochs):
    events = data["events"]
    previous = 0
    n = 0
    tasks = commands = 0
    assert len(data["cuts"]) == len(STEPS)
    for i, (cut, (group, action)) in enumerate(zip(data["cuts"], STEPS, strict=True)):
        schema(cut, "id group action at mark version count facts branch gaps audit proof")
        assert (cut["id"], cut["group"], cut["action"]) == (f"cut{i}", group, action)
        assert cut["branch"] == "not_run"
        at = cut["at"]
        assert stamp(at) and previous < at
        ver = sum(e["since"] <= at for e in epochs)
        assert whole(cut["version"]) and cut["version"] == ver > 0
        if action != "disconnected":
            assert at <= epochs[ver - 1]["end"]
        check_gaps(cut, epochs)
        if i:
            former = data["cuts"][i - 1]["gaps"]
            assert cut["gaps"][: len(former)] == former
        assert whole(cut["count"]) and cut["count"] == sum(e["available"] <= at for e in events)
        assert whole(cut["mark"]) and cut["mark"] == cut["count"] + i + ver + len(cut["gaps"])
        delta = events[n : cut["count"]]
        if action in CHANNELS.values():
            assert len(delta) == 1 and CHANNELS[delta[0]["entity"]] == action
            assert delta[0]["observed"] > previous
        else:
            assert len(delta) == (len(CHANNELS) if action == "baseline" else 0)
        n = cut["count"]
        expected = reconstruct(cut, events)
        assert cut["facts"] == expected, cut["id"]
        for k, x in cut["facts"].items():
            assert type(x["value"]) is type(expected[k]["value"])
        tasks += int(action == "explicit")
        commands += int(action == "sent")
        proof(cut, previous)
        counter(cut["audit"], at, (tasks, commands))
        previous = cut["audit"]["at"]
    assert n == len(events)
    counter(data["final"], previous, (tasks, commands))
    assert tasks == commands == 1


def check_stimuli(data):
    groups = {key: [r for r in data["cuts"] if r["group"] == key] for key in ORDER}

    def readings(group, key):
        return [r["facts"][key]["value"] for r in groups[group] if r["action"] == key]

    assert readings("hands", "occupied") == readings("hands", "water") == [True, False]
    assert readings("hands", "humidity") == [49, 48]
    assert readings("lamp", "light") == [True, False]
    assert readings("steam", "humidity") == [55, 61, 72, 78, 84, 70]
    assert readings("steam", "occupied") == readings("steam", "water") == [True, False]
    assert len({r["count"] for r in groups["kitchen"]}) == 1
    for c in groups["steam"][2:8]:
        assert c["facts"]["occupied"]["value"] is True and c["facts"]["water"]["value"] is True
    water = [
        data["events"][c["count"] - 1]["observed"] for c in groups["steam"] if c["action"] == "water"
    ]
    assert water[-1] - water[0] >= data["hold_seconds"]
    assert all(x["validity"] == "gap" for x in groups["gap"][1]["facts"].values())
    for c in groups["moved"][1:4]:
        assert c["facts"]["water"]["validity"] == "missing"
    assert readings("moved", "water") == [False]
    assert readings("takeover", "water") == [False, True, False]
    return water[-1] - water[0]


def verify(d, *, quick=False):
    if not __debug__:
        raise RuntimeError("核验必须启用断言")
    schema(
        d,
        "cuts events epochs training_denied origin core python schema hold_seconds real_devices external_messages loopback role client_methods deletion final optional_errors",
    )
    assert (
        whole(d["schema"])
        and d["schema"] == 1
        and d["origin"] == "isolated_ha"
        and d["role"] == "system-read-only"
    )
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", d[key]) for key in ("core", "python"))
    assert d["loopback"] in (["active"], ["pending"])
    assert whole(d["real_devices"]) and whole(d["external_messages"])
    assert d["real_devices"] == d["external_messages"] == 0 and d["training_denied"] is True
    assert whole(d["hold_seconds"]) and d["hold_seconds"] in ((1, 65) if quick else (65,))
    assert exact(
        d["deletion"], initial=1, training_denied=True, remaining=0, recheck=1, reader_closed=True
    )
    assert all(
        re.fullmatch(r"(?:homeassistant|custom_components)(?:\.[a-z_]+)+", s)
        for s in d["optional_errors"]
    )
    epochs = check_epochs(d)
    check_samples(d["events"], epochs)
    check_cuts(d, epochs)
    measured = check_stimuli(d)
    n = next(i for i, c in enumerate(d["cuts"]) if c["action"] == "explicit")
    return dict(
        steps=len(d["cuts"]),
        observations=len(d["events"]),
        passive_cuts=n,
        before_start=d["cuts"][n - 1]["audit"]["commands"],
        water_seconds=round(measured, 6),
        versions=len(epochs),
        outdated=sum(e["outdated"] for e in epochs),
        commands=d["final"]["commands"],
        sent_after_takeover=d["final"]["commands"] - d["cuts"][n + 1]["audit"]["commands"],
        remaining_after_withdrawal=d["deletion"]["remaining"],
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.add_argument("--quick", action="store_true", help="允许缩短的流程检查")
    args = p.parse_args()
    raw = args.path.read_bytes()
    answer = verify(json.loads(raw), quick=args.quick)
    print(json.dumps(dict(**answer, sha256=hashlib.sha256(raw).hexdigest()), indent=2))


if __name__ == "__main__":
    main()
