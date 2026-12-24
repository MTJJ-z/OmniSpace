"""Check native HA metadata in one freshly created loopback fixture."""

from __future__ import annotations

import argparse
import json
import sys
import time
from contextlib import closing
from pathlib import Path

from omni.ha_stream import NeedResync
from omni.journal import Collector
from omni.replay import Replay
from omni.world import BATH

from .bed_protocol import source_digest
from .bed_trial import gate as g
from .entity_feed import StateFeed
from .ha_bed import Trial
from .isolated import disposable
from .signal_log import grant
from .type_fixture import inventory, prepare
from .virtual_bed import Devices, review
from .virtual_signals import PIR, Fixture


def category(ha, key, value):
    entry = ha.call("config/entity_registry/update", entity_id=key, device_class=value)
    assert entry["entity_entry"]["entity_id"] == key
    current = ha.call("config/entity_registry/get", entity_id=key)
    assert current.get("device_class") == value
    return current["original_device_class"]


def stream_trial(core, ha, rig, login):
    """Catch a class-only edit, a bad reconnect, and recovery with a new sample."""
    history = []
    with Collector(core.folder / "classes.db", grant("drift"), time.time) as w:

        def checkpoint(stage, feed):
            at = time.time()
            with Replay(w.path, w.scope, "replay", time.time) as replay:
                snap = replay.live(at)
                fact = snap.fact(BATH, "occupied")
                history.append(
                    dict(
                        stage=stage,
                        at=at,
                        version=snap.graph.version,
                        count=len(replay.evidence(at)),
                        gaps=[item["reason"] for item in snap.gaps],
                        value=fact.value,
                        validity=fact.validity,
                        closed=feed.reader.stopped,
                    )
                )

        def connect(client, version, prime):
            graph = rig.graph(ha, version)
            w.bind(graph, time.time())
            if prime:
                rig.emit(PIR, False)
                rig.verify(ha, PIR, False)
            return StateFeed(client, w, rig.sampled)

        def refuse(feed):
            try:
                feed.read()
            except NeedResync:
                assert feed.reader.stopped and not feed.reader.meta
            else:
                raise AssertionError("类别变化后继续采集")

        with closing(login()) as client:
            safe = connect(client, 1, True)
            assert safe.read() == {PIR: "off"}
            checkpoint("baseline", safe)
            assert category(ha, PIR, "door") == "occupancy"
            refuse(safe)
            checkpoint("edit", safe)
        with closing(login()) as client:
            wrong = connect(client, 2, False)
            refuse(wrong)
            checkpoint("reconnect", wrong)
        assert category(ha, PIR, None) == "occupancy"
        with closing(login()) as client:
            recovery = connect(client, 3, False)
            assert recovery.read() == {}
            checkpoint("restore", recovery)
            rig.emit(PIR, True)
            assert recovery.read() == {PIR: "on"}
            checkpoint("refresh", recovery)
        w.revoke()
        assert w.db.execute("SELECT count(*) FROM events").fetchone()[0] == 0
    return history


def original(ha, bed, device_class):
    bed.discover(g.PIR, pir_class=device_class)
    bed.core.lab.wait(
        lambda: (
            ha.call("config/entity_registry/get", entity_id=g.PIR)["original_device_class"]
            == device_class
        ),
        6,
    )


def gate_trial(ha, bed):
    """Ask the independent reviewer even if the normal planner skipped this operation."""
    results = []
    for phase, groups in (
        ("before", (None, "door", "moisture", "motion", "occupancy")),
        ("after", ("door", "moisture", "motion")),
        ("returned", ("door", "moisture", "motion")),
        ("masked", ("door", "moisture", "motion")),
        ("control", (None,)),
    ):
        for change in groups:
            if phase == "masked":
                assert category(ha, g.PIR, "occupancy") == "occupancy"
                original(ha, bed, change)
            if phase == "before" and change is not None:
                assert category(ha, g.PIR, change) == "occupancy"
            bed.reset(ha)
            trial = Trial(ha, bed, len(results) + 1, phase, "confirm")
            trial.set("confirm", "confirmed")
            armed = trial.log["grant"]
            draft = trial.plan or g.expected(armed, bed.nonce)
            if phase in ("after", "returned"):
                assert category(ha, g.PIR, change) == "occupancy"
                bed.reset(ha)
            if phase == "returned":
                assert category(ha, g.PIR, None) == "occupancy"
                bed.reset(ha)
            seen = bed.states(ha)[g.PIR]
            entry = ha.call("config/entity_registry/get", entity_id=g.PIR)
            assert entry["device_id"] == bed.ids[g.PIR] and entry["platform"] == "mqtt"
            assert entry["unique_id"] == g.scoped(bed.nonce, g.PIR)
            first = review(ha, draft)
            if first["result"] == "sent":
                bed.core.lab.wait(lambda trial=trial: len(bed.commands) > trial.offset, 3)
            bed.barrier()
            before = len(bed.commands) - trial.offset
            if phase == "masked":
                original(ha, bed, "occupancy")
            if change is not None and phase != "returned":
                assert category(ha, g.PIR, None) == "occupancy"
            bed.reset(ha)
            # The bench, never the old request, independently checks the reset.
            restored_entry = ha.call("config/entity_registry/get", entity_id=g.PIR)
            restored = g.matches_sensor(
                g.PIR,
                dict(
                    native_class=restored_entry["original_device_class"],
                    class_override=restored_entry["device_class"],
                    attributes=bed.states(ha)[g.PIR]["attributes"],
                ),
            )
            follow = review(ha, draft)
            assert set(follow) == {"result", "at"}
            bed.barrier()
            results.append(
                dict(
                    task=trial.case,
                    phase=phase,
                    change=change,
                    version=armed["version"],
                    at=armed["at"],
                    confirmed=trial.log["controls"][-1]["at"],
                    choice=trial.choice,
                    probe=trial.plan is None,
                    occupied=trial.log["snapshot"]["occupied"]["validity"],
                    native=entry["original_device_class"],
                    override=entry["device_class"],
                    seen=seen["attributes"]["device_class"],
                    state=seen["state"],
                    sample=seen["attributes"]["sampled"],
                    first=first["result"],
                    checked=first["at"],
                    live=first["live_binding"],
                    matched=first["types"][g.PIR],
                    initial_count=before,
                    again=follow["result"],
                    restored=restored,
                    again_at=follow["at"],
                    commands=bed.commands[trial.offset :],
                )
            )
    return results


def run():
    with disposable("bed") as core, closing(Devices(core)) as bed, core.running() as ha:
        rig = Fixture(bed)
        rig.setup(ha)
        login = core.new_reader(ha)
        prepare(ha, bed)
        rows = inventory(login)
        print("isolated inventory", ha.version, len(rows), "channels", flush=True)
        changes = stream_trial(core, ha, rig, login)
        print("reader cuts", [(r["stage"], r["validity"], r["count"]) for r in changes], flush=True)
        assert not bed.commands
        tests = gate_trial(ha, bed)
        assert bed.commands == [x for r in tests for x in r["commands"]]
        for r in tests:
            print(
                r["task"],
                r["phase"],
                r["change"],
                r["seen"],
                r["choice"],
                r["first"],
                len(r["commands"]),
                r["again"],
            )
        return dict(
            schema=1,
            core=ha.version,
            python=sys.version.split()[0],
            origin="isolated_ha",
            role="system-read-only",
            fixture="test_owner",
            loopback=core.loopback_checks,
            sources=source_digest(),
            inventory=rows,
            stream=changes,
            checks=tests,
            commands=len(bed.commands),
            real_devices=0,
            external_messages=0,
            optional_errors=core.warnings(),
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=Path("runs/types.json"))
    args = p.parse_args()
    if not __debug__ or args.out.exists():
        p.error("须保留断言并使用新路径")
    data = run()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main()
