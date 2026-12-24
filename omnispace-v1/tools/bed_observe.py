"""Read isolated registry and state evidence and feed the same v1 planner."""

from __future__ import annotations

import time
from dataclasses import asdict
from datetime import datetime

from omni.bedroom import COMMAND, MASTER, Permit, Scene, propose
from omni.world import Binding, Sample, project

from .bed_trial import gate as g
from .virtual_bed import control

META = (
    "mode",
    "setpoint",
    "temperature",
    "temperature_unit",
    "cause",
    "serial",
    "sampled",
    "assumed_state",
    "restored",
    "unit_of_measurement",
    "device_class",
    "state_class",
)


def read_states(ha, bed):
    states = {}
    for name, row in bed.states(ha).items():
        if name not in g.TAGS:
            continue
        e = ha.call("config/entity_registry/get", entity_id=name)
        attrs = {k: v for k, v in row["attributes"].items() if k in META}
        attrs["reported"] = datetime.fromisoformat(row["last_updated"]).timestamp()
        verified = (
            e["platform"] == "mqtt"
            and e["unique_id"] == g.scoped(bed.nonce, name)
            and e["device_id"] == bed.ids[name]
        )
        states[name] = dict(
            state=row["state"],
            device=e["device_id"],
            verified=verified,
            native_class=e.get("original_device_class"),
            class_override=e.get("device_class"),
            registry=[name.split(".")[0], e["platform"], e["unique_id"]],
            attributes=attrs,
        )
    return states


def arm(ha, bed, case, mode, *, room=MASTER, member="U"):
    base = ha.get()
    source = read_states(ha, bed)
    read_at = time.time()
    grant = control(ha, case, mode=mode)
    assert grant["result"] == "armed", grant
    assert grant["at"] >= read_at
    grant["registry"] = {k: source[k]["registry"] for k in g.REQUIRED}
    bindings = []
    snapshot = base["ha_snapshot"]["house"]
    for key, kind in ((g.TEMP, "temperature"), (g.PIR, "occupied"), (g.AC, "mode"), (g.SPARE, "mode")):
        state = source[key]
        device = "ha/" + state["device"]
        is_meter = key == g.TEMP
        params = dict(
            node=device,
            entity=key,
            platform=state["registry"][1],
            uid=state["registry"][2],
            lineage="mqtt/" + state["registry"][2],
            verified=state["verified"],
            online=state["state"] != "unavailable",
        )
        if kind == "mode":
            verifies = () if mode == "ir" else ("mode", "setpoint")
            bindings.append(Binding(feature=kind, actions=(COMMAND,), verifies=verifies, **params))
            if verifies:
                bindings.append(
                    Binding(feature="setpoint", attribute="temperature", unit="°C", **params)
                )
        else:
            assert snapshot["nodes"][device]["frame"] == MASTER
            bindings.append(
                Binding(feature=kind, target=MASTER, unit="°C" if is_meter else None, **params)
            )
    graph = project(g.FIXTURE, grant["version"], base["model"], bindings, house=snapshot)
    samples = []
    for b in bindings:
        row = source[b.entity]
        attrs = row["attributes"]
        value = row["state"] if b.attribute == "state" else attrs.get(b.attribute)
        unit = attrs.get("unit_of_measurement") if b.entity == g.TEMP else b.unit
        observed = attrs.get("sampled")
        quality = "assumed" if attrs.get("assumed_state") or attrs.get("restored") else "valid"
        if b.entity in g.SENSOR_TYPES and not g.matches_sensor(b.entity, row):
            quality = "invalid"
        samples.append(
            Sample(
                f"{b.uid}/{attrs.get('serial')}/{b.attribute}",
                graph.home,
                graph.version,
                b.entity,
                b.registry,
                value,
                attrs["reported"],
                read_at,
                read_at,
                observed,
                unit,
                quality=quality,
                attribute=b.attribute,
                baseline=True,
            )
        )
    now = grant["at"]
    ac = graph.lookup(g.AC)
    permit = Permit(
        g.FIXTURE,
        "U",
        MASTER,
        "ha/" + grant["ids"][g.AC],
        ("climate", "mqtt", g.scoped(bed.nonce, g.AC)),
        COMMAND,
        26,
        "auto" if mode == "ir" else mode,
        grant["revision"],
        grant["version"],
        grant["expires"],
    )
    scene = Scene(
        graph,
        graph.fact(samples, MASTER, "temperature", now),
        graph.fact(samples, MASTER, "occupied", now),
        graph.fact(samples, ac.node, "mode", now),
        permit,
        False,
        now,
        25,
        27,
    )
    task = dict(id=case, member=member, room=room)
    decision = propose(task, scene)
    # A private fixture's one-way IR case is represented as a capability override.
    return dict(
        trigger="explicit",
        task=task,
        grant=grant,
        snapshot=scene.evidence(),
        decision=asdict(decision),
        started=now,
        read_at=read_at,
        reviews=[],
        controls=[],
        events=[],
        commands=[],
        notices=[],
    )
