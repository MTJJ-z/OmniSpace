"""Independently check trial chronology, scoped fixture versions and actual MQTT counts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from .bed_protocol import source_digest
from .bed_trial import gate as g
from .order_protocol import ORDER_SEED, PROFILES, schedule

DENY = {
    "same": "sample_conflict",
    "late": "late_sample",
    "before": "sample_conflict",
    "moved": "unconfirmed_sample",
}
EXPECTED = {g.TEMP: ("26", "22"), g.PIR: ("on", "off"), g.AC: ("heat", "off")}


def keys(d, labels):
    assert type(d) is dict and set(d) == set(labels.split()), labels


def exact(d, **fields):
    for k, v in fields.items():
        assert type(d[k]) is type(v) and d[k] == v, (k, d[k], v)


def num(x):
    assert type(x) is int and x >= 0
    return x


def stamp(x):
    assert type(x) is float and 0 < x < 2**44
    return x


def observation(x, key, expected, after, serial):
    keys(x, "state setpoint serial sampled reported seen")
    exact(x, state=expected)
    assert num(x["serial"]) > serial
    assert stamp(x["sampled"]) <= stamp(x["reported"]) <= stamp(x["seen"])
    assert after <= x["reported"]
    if key == g.AC:
        assert type(x["setpoint"]) in (float, int) and x["setpoint"] == 20
    else:
        assert x["setpoint"] is None


def check_profile(row, previous, serial):
    key, p = row["key"], row["profile"]
    unsafe, safe = EXPECTED[key]
    samples = row["samples"]
    move = row["move"]
    since = row["first"]["since"]
    assert type(samples) is list and len(samples) == {"recovered": 3, "moved": 1}.get(p, 2)
    first, last = samples[0], samples[-1]
    start = stamp(first["sampled"])
    assert previous < start
    for i, x in enumerate(samples):
        value = unsafe if not i and p not in ("echo", "moved", "restored") else safe
        observation(x, key, value, previous, serial)
        previous, serial = x["seen"], x["serial"]
    if p in ("before", "moved", "restored"):
        assert last["seen"] <= row["read"]
    else:
        assert row["confirmed"] <= start
    assert last["seen"] <= row["first"]["at"]
    if p in ("moved", "restored"):
        keys(move, "start away returned")
        assert (
            first["seen"]
            <= stamp(move["start"])
            <= stamp(move["away"])
            <= stamp(move["returned"])
            <= row["read"]
        )
        assert move["away"] <= since <= move["returned"]
        if p == "restored":
            assert max(since, move["returned"]) <= last["sampled"]
    else:
        assert move is None and since <= start
        next_at = samples[1]["sampled"]
        if p == "late":
            assert since <= next_at <= row["read"] < start
        elif p == "fresh":
            assert first["seen"] <= next_at and next_at > start
        else:
            assert start == next_at
        if p == "recovered":
            assert samples[1]["seen"] <= last["sampled"] and last["sampled"] > start
    return serial


def check_review(r, row, repeated):
    key, p = row["key"], row["profile"]
    expected = DENY.get(p, "sent")
    sends = int(expected == "sent")
    status = (
        "current"
        if repeated
        else {
            "late": "late",
            "same": "conflict",
            "before": "conflict",
            "moved": "previous_binding",
        }.get(p, "current")
    )
    keys(r, "result at verified version since identity_changed targets order readings count types")
    exact(
        r,
        result="duplicate" if repeated and sends else expected,
        count=sends,
        version=row["version"],
        identity_changed=False,
        targets=[g.AC],
    )
    assert set(r["types"]) == set(g.SENSOR_TYPES)
    assert all(v is True for v in r["types"].values())
    assert stamp(r["since"]) <= row["armed"]
    assert row["confirmed"] <= stamp(r["at"]) <= stamp(r["verified"]) < row["expires"]
    assert set(r["order"]) == set(r["readings"]) == set(g.ORDERED)
    reports = [row["refreshed"]] if repeated else row["samples"]
    for k in g.ORDERED:
        sample = r["readings"][k]
        keys(sample, "state sampled")
        exact(sample, state=EXPECTED[k][1])
        t = stamp(sample["sampled"])
        assert 0 <= r["at"] - t <= g.TTL
        if repeated:
            assert row["first"]["verified"] <= t
        if k == key:
            assert t == reports[-1]["sampled"]
        known = r["order"][k]
        keys(known, "status latest")
        if status == "previous_binding":
            assert t < r["since"]
            exact(known, status="previous_binding", latest=None)
        else:
            assert r["since"] <= t
            exact(
                known,
                status=status if k == key else "current",
                latest=max(x["sampled"] for x in reports) if k == key else t,
            )


def check_trial(row, i, cycle, key, profile, previous, serial):
    keys(
        row,
        "task cycle key profile read armed expires version confirmed samples move first refreshed follow commands",
    )
    exact(row, task=f"B{i:03d}", cycle=cycle, key=key, profile=profile)
    assert num(row["version"]) >= 1
    assert (
        previous
        < stamp(row["read"])
        <= stamp(row["armed"])
        <= stamp(row["confirmed"])
        < stamp(row["expires"])
    )
    assert row["armed"] + g.WINDOW == row["expires"]
    first, follow = row["first"], row["follow"]
    serial = check_profile(row, previous, serial)
    check_review(first, row, False)
    assert all(previous < x["sampled"] for x in first["readings"].values())
    refresh = row["refreshed"]
    observation(refresh, key, EXPECTED[key][1], first["verified"], serial)
    assert first["verified"] <= refresh["sampled"] <= refresh["seen"] <= follow["at"]
    assert first["since"] == follow["since"]
    check_review(follow, row, True)
    assert type(row["commands"]) is list and len(row["commands"]) == first["count"] == follow["count"]
    for cmd in row["commands"]:
        keys(cmd, "command received retained qos")
        keys(cmd["command"], "task mode setpoint")
        exact(cmd, retained=False, qos=0)
        exact(cmd["command"], task=row["task"], mode="heat", setpoint=26)
        assert first["at"] <= stamp(cmd["received"]) <= first["verified"]
    return follow["verified"], refresh["serial"]


def verify(data, *, pilot=False):
    if not __debug__:
        raise RuntimeError("为核对原始记录需启用断言")
    keys(
        data,
        "schema origin core python role trigger mode room sources loopback seed rounds real_devices external_messages cases commands optional_errors",
    )
    exact(
        data,
        schema=1,
        origin="isolated_ha",
        role="test_owner",
        trigger="explicit",
        mode="confirm",
        room=g.ROOM,
        sources=source_digest(),
        loopback=["pending"],
        seed=ORDER_SEED,
        real_devices=0,
        external_messages=0,
    )
    for version in ("core", "python"):
        assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", data[version])
    errors = data["optional_errors"]
    assert type(errors) is list and all(re.fullmatch(r"homeassistant\.[a-z_.]+", k) for k in errors)
    rounds = num(data["rounds"])
    assert (1 if pilot else 5) <= rounds <= 30
    cases = data["cases"]
    assert type(cases) is list and len(cases) == len(PROFILES) * len(EXPECTED) * rounds
    serial = previous = 0
    counts = Counter()
    for i, (cycle, key, profile) in enumerate(schedule(rounds), start=1):
        row = cases[i - 1]
        previous, serial = check_trial(row, i, cycle, key, profile, previous, serial)
        if i > 1:
            prior = cases[i - 2]
            assert row["version"] == prior["version"] + (2 if row["move"] else 0)
            if not row["move"]:
                assert row["first"]["since"] == prior["first"]["since"]
        counts[row["first"]["result"]] += 1
    assert num(data["commands"]) == sum(len(c["commands"]) for c in cases) == counts["sent"]
    return dict(
        trials=len(cases),
        cycles=rounds,
        first=dict(counts),
        post_recheck=sum(c["follow"]["count"] - c["first"]["count"] for c in cases),
        rejected_commands=sum(len(c["commands"]) for c in cases if c["profile"] in DENY),
        changes=sum(bool(c["move"]) for c in cases),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.add_argument("--pilot", action="store_true", help="允许少于五轮的流程检查")
    args = p.parse_args()
    raw = args.path.read_bytes()
    print(
        json.dumps(
            verify(json.loads(raw), pilot=args.pilot) | {"sha256": hashlib.sha256(raw).hexdigest()},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
