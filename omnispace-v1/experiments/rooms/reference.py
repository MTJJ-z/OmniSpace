"""Slow independent check through the existing Object query, using synthetic events."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

import numpy as np

from omni import room_channels as s
from omni.world import Binding, Graph, Node, Sample

from .inputs import Reports, resolve

FEATURES = {"bath_occupied": "occupied", "living_occupied": "occupied", "outside": "temperature"}
LOCAL = ("late", "weekend")


def snapshot(rows: Reports, i: int):
    edit = int(rows.edit[i])
    anchors = int(rows.installation[i]) ^ (s.POD if edit == s.MOVE else 0)
    addresses = s.mapping(anchors)
    layout = s.current_layout(int(rows.layout[i]), edit)
    nodes = [Node(f"room:{k}", "room", str(k), None) for k in range(3)]
    ids = {}
    for group in s.clusters(layout, "object"):
        k = group[0]
        node = Node(f"device:{k}", "device", s.ROLES[k], f"room:{s.ZONES[k]}")
        nodes.append(node)
        for slot in group:
            ids[slot] = node.id
    bindings = {}
    for j, role in enumerate(s.ROLES):
        if role in LOCAL:
            continue
        unit = s.UNITS.get(role)
        domain = "sensor" if unit else "binary_sensor"
        idx = addresses[j]
        renewal = edit == s.REPLACE and j in s.affected(edit)
        uid = f"synthetic_{idx}_v{2 if renewal else 1}"
        ok = edit != s.UNBOUND or j not in s.affected(edit)
        b = Binding(
            ids[j],
            FEATURES.get(role, role),
            f"{domain}.slot_{idx}",
            "mqtt",
            uid,
            uid,
            s.TTL,
            unit=unit,
            verified=ok,
        )
        mirror = replace(
            b, entity=f"{domain}.panel_{idx}", platform="template", uid="virtual_" + uid, derived=True
        )
        bindings[j] = b, mirror
    version = 2 if edit in (s.REPLACE, s.MOVE, s.UNBOUND) else 1
    graph = Graph(
        f"synthetic/{i}",
        version,
        tuple(nodes),
        (),
        tuple(item for pair in bindings.values() for item in pair),
    )
    return graph, bindings


def check_event(graph, bindings, rows, i, j, t, stats):
    b, alias = bindings[j]
    edit = int(rows.edit[i])
    changed = j in s.affected(edit)
    q = int(rows.quality[i, j, t])
    age = int(rows.age[i, j, t])
    lag = int(rows.lag[i, j, t])
    value = float(rows.values[i, j, t])
    at = 10000 + s.OFFSETS[t]
    if changed and s.OFFSETS[t] >= s.CHANGE_AT:
        if edit == s.LOSS:
            age = lag = 0
            q = s.OFFLINE
        elif edit == s.UNBOUND:
            age = lag = 0
            q = s.OK
    previous = changed and edit in (s.MOVE, s.REPLACE, s.UNBOUND) and s.OFFSETS[t] - age < s.CHANGE_AT
    seen = at - age
    visible = seen + lag
    raw = value if b.unit else bool(value)
    contradiction = value + 1 if b.unit != "%" else (100 if value != 100 else 25)
    if b.unit is None:
        contradiction = not raw
    unit = b.unit
    if unit == "W" and i % 2 == 1:
        stats["kilowatt_packets"] += 1
        raw = raw / 1000
        contradiction = contradiction / 1000
        unit = "kW"
    if q == s.OFFLINE:
        raw = "unavailable"
    sample = Sample(
        "primary",
        graph.home,
        graph.version - int(previous),
        b.entity,
        b.registry,
        raw,
        seen,
        seen + lag // 2,
        visible,
        seen,
        unit=unit,
        quality="invalid" if q == s.INVALID else "valid",
    )
    # Replayed, foreign and future messages all contain material that would
    # affect the answer if accepted. The panel is intentionally unreliable.
    packets = [
        replace(sample, event_id="other_home", home="other", value=contradiction),
        replace(sample, event_id="future", value=contradiction, available_at=at + 1),
        replace(sample, event_id="old", version=graph.version - 1, value=contradiction),
        replace(sample, event_id="wrong", registry=("wrong", "mqtt", "another"), value=contradiction),
    ]
    if q != s.MISSING:
        packets.extend(
            (
                sample,
                replace(sample, event_id="retry"),
                replace(
                    sample,
                    event_id="panel",
                    entity=alias.entity,
                    registry=alias.registry,
                    value=contradiction,
                ),
            )
        )
        if q == s.CONFLICT:
            packets.append(replace(sample, event_id="tie", value=contradiction))
    f = graph.fact(packets, b.node, b.feature, at)
    assert not {r["event_id"] for r in f.evidence}.intersection(
        ("future", "old", "wrong", "other_home")
    )
    if f.valid:
        assert len({r["lineage"] for r in f.evidence if r["validity"] == "valid"}) == 1
        assert sum(r["validity"] == "valid" and not r["duplicate"] for r in f.evidence) == 1
        stats["one_source"] += 1
    stats["checks"] += 1
    stats["retries"] += sum(r["event_id"] == "retry" and r["duplicate"] for r in f.evidence)
    stats["aliases"] += sum(r["event_id"] == "panel" for r in f.evidence)
    if previous and (s.OFFSETS[t] < s.CHANGE_AT or visible <= at):
        assert not f.valid
        state = s.PRIOR
    elif f.validity == "unverified":
        state = s.INVALID
    elif f.validity in ("missing", "assumed") and any(
        r["event_id"] == "primary" and r["validity"] == "missing" and r["value"] == "unavailable"
        for r in f.evidence
    ):
        # A retained template may be reported as assumed when the direct source
        # is missing. Only the visible primary's explicit unavailable flag counts.
        stats["offline_with_template"] += int(f.validity == "assumed")
        state = s.OFFLINE
    else:
        if f.validity not in s.STATUS:
            raise AssertionError(
                (i, j, t, q, f.validity, [(r["event_id"], r["validity"]) for r in f.evidence])
            )
        state = s.STATUS.index(f.validity)
    return state, f.value if f.valid else 0.0, age if f.valid else 0


def verify(rows: Reports):
    """Run on a small deterministic panel. It is independent of fitting and scoring."""
    view = resolve(rows)
    encoded = view.encode().reshape(len(rows), s.COUNT, s.FRAMES, -1)
    stats = Counter()
    for i in range(len(rows)):
        graph, bindings = snapshot(rows, i)
        assert all(not b.actions for b in graph.bindings)
        for j in bindings:
            for t in range(s.FRAMES):
                state, value, age = check_event(graph, bindings, rows, i, j, t, stats)
                assert int(view.state[i, j, t]) == state, (i, j, t, view.state[i, j, t], state)
                # Object temperature conversion rounds to four decimals.
                assert abs(float(view.values[i, j, t]) - value) < 1e-4
                expected = s.frame(s.ROLES[j], value, age, state)
                if not np.allclose(encoded[i, j, t], expected, atol=1.1e-5):
                    raise AssertionError((i, j, t, encoded[i, j, t], expected))
    return dict(stats)
