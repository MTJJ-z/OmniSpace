"""Recompute type coverage, review evidence and registry-edit cutoffs from a lab record."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from omni.type_archive import MASKS, compare

from .bed_trial import gate as g
from .order_protocol import source_digest
from .type_fixture import EXPECTED, EXTRA
from .verify_order import exact, keys, num, stamp
from .virtual_signals import HUM, LAMP, PIR, WATER

BASE = {
    g.TEMP: ("temperature", "°C"),
    g.PIR: ("occupancy", None),
    g.IR: (None, None),
    g.AC: (None, "°C"),
    PIR: ("occupancy", None),
    HUM: ("humidity", "%"),
    LAMP: ("light", None),
    WATER: (None, None),
}


def coverage(rows):
    assert type(rows) is list and len(rows) == len(EXPECTED)
    for item, (key, attr) in zip(rows, EXPECTED, strict=True):
        keys(item, "entity attribute device_class state_class unit present")
        if key in EXTRA:
            fields = EXTRA[key][1]
            kind, unit, period = (
                fields.get("device_class"),
                fields.get("unit_of_measurement"),
                fields.get("state_class"),
            )
        else:
            kind, unit = BASE[key]
            period = None
        exact(
            item,
            entity=key,
            attribute=attr,
            device_class=kind,
            unit=unit,
            state_class=period,
            present=attr != "current_temperature",
        )
    full = compare(rows)
    metrics = {}
    for field in MASKS:
        auto = available = correct = 0
        resolution = Counter()
        for item in full:
            hint = item["views"][field]
            resolution[hint["resolution"]] += 1
            actual = hint["feature"] or hint["resolution"]
            target = EXPECTED[item["entity"], item["attribute"]]
            if hint["resolution"] == "auto":
                auto += 1
                available += int(item["present"])
                correct += int(actual == target)
            if field == "full":
                assert actual == target, (item["entity"], target, actual)
        metrics[field] = dict(resolution=resolution, auto_errors=auto - correct, present_auto=available)
    return metrics


def stream(rows):
    expected = [
        ("baseline", 1, 1, 0, "valid", False, False),
        ("edit", 1, 1, 1, "gap", None, True),
        ("reconnect", 2, 1, 2, "missing", None, True),
        ("restore", 3, 1, 2, "missing", None, False),
        ("refresh", 3, 2, 2, "valid", True, False),
    ]
    last = 0
    assert type(rows) is list and len(rows) == len(expected)
    for item, (stage, version, count, gaps, validity, value, closed) in zip(
        rows, expected, strict=True
    ):
        keys(item, "stage at version count gaps value validity closed")
        exact(
            item,
            stage=stage,
            version=version,
            count=count,
            gaps=["identity"] * gaps,
            value=value,
            validity=validity,
            closed=closed,
        )
        assert last < stamp(item["at"])
        last = item["at"]
    return last


def guards(rows, previous):
    changes = ("door", "moisture", "motion")
    sequence = [
        ("before", None),
        *(("before", x) for x in changes),
        ("before", "occupancy"),
        *((phase, x) for phase in ("after", "returned", "masked") for x in changes),
        ("control", None),
    ]
    assert type(rows) is list and len(rows) == len(sequence)
    decisions = Counter()
    minimum = 1
    for i, (r, (phase, change)) in enumerate(zip(rows, sequence, strict=True), start=1):
        keys(
            r,
            "task phase change version at confirmed choice probe occupied native override seen state sample first checked live matched initial_count again restored again_at commands",
        )
        native = change if phase == "masked" else "occupancy"
        override = {"masked": "occupancy", "before": change, "after": change}.get(phase)
        visible = override or native
        probe = phase == "masked" or (phase == "before" and change in changes)
        edits = {"after": 1, "returned": 2}.get(phase, 0)
        reason = "binding_changed" if edits else "signal_type_changed" if probe else "sent"
        allowed = reason == "sent"
        assert num(r["version"]) >= minimum
        exact(
            r,
            task=f"B{i:03d}",
            phase=phase,
            change=change,
            choice="skip" if probe else "confirm",
            probe=probe,
            occupied="invalid" if probe else "valid",
            native=native,
            override=override,
            seen=visible,
            state="off",
            first=reason,
            live=r["version"] + edits,
            matched=visible == native == "occupancy",
            initial_count=int(allowed),
            again="duplicate" if allowed else reason,
            restored=True,
        )
        assert (
            previous
            < stamp(r["at"])
            <= stamp(r["confirmed"])
            <= stamp(r["checked"])
            < stamp(r["again_at"])
            < r["at"] + g.WINDOW
        )
        t = stamp(r["sample"])
        assert previous < t <= r["checked"] <= t + g.TTL
        assert r["confirmed"] <= t if edits else t <= r["at"]
        assert type(r["commands"]) is list and len(r["commands"]) == int(allowed)
        if allowed:
            [wire] = r["commands"]
            keys(wire, "command received retained qos")
            keys(wire["command"], "task mode setpoint")
            exact(wire, retained=False, qos=0)
            exact(wire["command"], task=r["task"], mode="heat", setpoint=26)
            assert r["checked"] <= stamp(wire["received"]) <= r["again_at"]
        decisions[reason] += 1
        minimum = r["live"]
        previous = r["again_at"]
    return decisions


def verify(doc):
    if not __debug__:
        raise RuntimeError("请启用断言以核验实测记录")
    keys(
        doc,
        "schema core python origin role fixture loopback sources inventory stream checks commands real_devices external_messages optional_errors",
    )
    exact(
        doc,
        schema=1,
        origin="isolated_ha",
        role="system-read-only",
        fixture="test_owner",
        loopback=["pending"],
        sources=source_digest(),
        real_devices=0,
        external_messages=0,
    )
    for version in ("core", "python"):
        assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", doc[version])
    errors = doc["optional_errors"]
    assert type(errors) is list and all(re.fullmatch(r"homeassistant\.[a-z_.]+", v) for v in errors)
    metrics = coverage(doc["inventory"])
    last = stream(doc["stream"])
    counts = guards(doc["checks"], last)
    exact(doc, commands=counts["sent"])
    return dict(
        entities=len({row["entity"] for row in doc["inventory"]}),
        channels=len(doc["inventory"]),
        masks=metrics,
        read_cutoffs=len(doc["stream"]),
        conditions=len(doc["checks"]),
        decisions=counts,
        post_recheck=sum(len(r["commands"]) - r["initial_count"] for r in doc["checks"]),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    raw = p.parse_args().path.read_bytes()
    summary = verify(json.loads(raw))
    print(json.dumps(summary | dict(sha256=hashlib.sha256(raw).hexdigest()), indent=2))


if __name__ == "__main__":
    main()
