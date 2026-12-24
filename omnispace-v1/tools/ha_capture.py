"""Exercise subscribe_entities against real Core with disposable virtual devices only."""

from __future__ import annotations

import argparse
import json
import select as sockets
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from threading import Lock

from omni.journal import Collector, Grant
from omni.native import checked_binding
from omni.replay import Replay
from omni.world import LIVING, Binding, project

from .entity_feed import StateFeed
from .isolated import disposable

HUM = "sensor.air_humidity"
MIST = "switch.air_mist"
POWER = "sensor.air_mist_power"
CHANNELS = {HUM: ("humidity", "%", LIVING), MIST: ("mist", None, None), POWER: ("power", "W", None)}
TOPICS = {"lab/" + k.split(".")[1]: k for k in CHANNELS}
HOME = "Core-air"
SCOPE = "air-capture"


def now():
    return int(time.time())


def source(broker):
    from air_sim import Air

    class InstrumentedAir(Air):
        # Instrument the virtual producer before it publishes. HA's update time
        # must never stand in for the device's measurement time.
        def __init__(self, port):
            self.stamps = []
            self.lock = Lock()
            super().__init__(port)

        def send(self, topic, value):
            if topic in TOPICS:
                with self.lock:
                    self.stamps.append((TOPICS[topic], str(value).lower(), time.time()))
            return super().send(topic, value)

        def sampled(self, reading):
            with self.lock:
                return next(
                    (
                        stamp
                        for address, value, stamp in reversed(self.stamps)
                        if address == reading.entity
                        and value == reading.state.lower().removesuffix(".0")
                        and stamp <= reading.changed
                    ),
                    None,
                )

    return InstrumentedAir(broker)


def graph_for(ha, model):
    links = []
    for name, (feature, unit, target) in CHANNELS.items():
        entry = ha.call("config/entity_registry/get", entity_id=name)
        assert (
            entry["platform"] == "mqtt"
            and entry["unique_id"] == name.split(".")[1]
            and entry["device_id"]
        )
        links.append(
            checked_binding(
                Binding(
                    "ha/" + entry["device_id"],
                    feature,
                    name,
                    "mqtt",
                    entry["unique_id"],
                    "source/" + entry["unique_id"],
                    target=target,
                    unit=unit,
                ),
                entry,
            )
        )
    payload = ha.get()
    assert payload["model"] == model
    graph = project(HOME, 1, model, links, house=payload["ha_snapshot"]["house"])
    assert all(graph.node(b.node).parent == LIVING for b in graph.bindings)
    assert graph.lookup(MIST).node == graph.lookup(POWER).node != graph.lookup(HUM).node
    return graph


def record(core, ha, reader, air, graph, policy, scenario):
    import air_lab as spec

    lab = core.lab
    path = core.folder / (scenario + ".sqlite3")

    def select(option):
        # Fixed lab-only driver. No URL, token, service or address is accepted as input.
        ha.call(
            "call_service",
            domain="select",
            service="select_option",
            target={"entity_id": "select.air_scenario"},
            service_data={"option": option},
        )
        lab.await_state(ha, "select.air_scenario", option)

    select("reset")
    lab.await_state(ha, spec.STAGE, "ready")
    for key, value in ((HUM, 48), (MIST, "off"), (POWER, 0)):
        lab.await_state(ha, key, value)
    cuts = []
    graph_channels = {b.entity: b.slot for b in graph.bindings}
    with Collector(path, policy, time.time) as writer, closing(reader()) as client:
        writer.bind(graph, policy.start, received=time.time(), visible=time.time())
        feed = StateFeed(client, writer, air.sampled)
        readout = feed.readout
        current = feed.read()
        start = len(air.commands)
        assert current[MIST] == "off" and float(current[HUM]) == 48

        def freeze():
            id = f"cursor{len(cuts)}"
            cut, mark = writer.checkpoint(scenario, id, "observed")
            cuts.append(dict(id=id, time=cut, frozen=time.time(), mark=mark, count=len(readout)))

        freeze()
        select(scenario)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            update = feed.read()
            current.update(update)
            freeze()
            if scenario == "missing" and current[HUM] in ("unknown", "unavailable"):
                break
            if scenario == "offline" and current[MIST] == "unavailable" and float(current[HUM]) == 39:
                break
            if scenario == "silent" and float(current[HUM]) == 39:
                break
            if (
                scenario in ("dry", "delay")
                and float(current[HUM]) == 57
                and current[MIST] == "off"
                and float(current[POWER]) == 0
            ):
                break
        else:
            raise TimeoutError("湿度实验未结束")
        lab.await_state(
            ha, spec.STAGE, scenario if scenario in {"silent", "missing", "offline"} else "done"
        )
        if scenario in {"silent", "missing", "offline"}:
            # Cover the full six-minute simulated delay in the silent case.
            # A scenario-end marker by itself cannot establish missing feedback.
            span = 7 if scenario == "silent" else 1
            ready, _, _ = sockets.select([client.ws.sock], [], [], span)
            if ready:
                raise ValueError("观察窗口内出现额外的设备变化")
            freeze()
        end_time = time.time()
        final = time.time()
        commands = [
            {"value": x["payload"], "time": datetime.fromisoformat(x["time"]).timestamp()}
            for x in air.commands[start:]
            if x["topic"] == "lab/air_mist/set"
        ]
        expected = {"missing": [], "offline": [], "silent": ["ON"]}.get(scenario, ["ON", "OFF"])
        assert [q["value"] for q in commands] == expected
    with (
        Replay(path, SCOPE, "replay", time.time) as replay,
        Replay(path, SCOPE, "state", time.time) as training,
    ):
        journal = replay.evidence(final)
        assert len(journal) == len(readout) == feed.discarded
        assert feed.outdated == feed.filtered == 0
        for event, entry in zip(readout, journal, strict=True):
            sample = entry["sample"]
            assert sample["event_id"] == event["event"]
            if event["state"] not in {"unknown", "unavailable"}:
                assert event["observed"] is not None
            for field in ("observed", "occurred", "received"):
                assert sample[field + "_at"] == event[field]
            assert sample["available_at"] == event["accepted"] <= event["available"]
        for cut in cuts:
            past = training.before(cut["id"], final)
            assert len(past.samples) == cut["count"] and past.mark == cut["mark"]
            assert tuple(past.samples) == replay.live(cut["time"]).samples
            readings = {}
            for entity, slot in graph_channels.items():
                fact = past.fact(*slot)
                readings[entity] = {
                    "value": fact.value,
                    "validity": fact.validity,
                    "event": fact.evidence[-1]["event_id"] if fact.evidence else None,
                }
            cut["readings"] = readings
        assert all(r["actor"] == "unknown" for r in journal)
        assert not any(b.actions for b in past.graph.bindings)
        assert all(q["choice"] is None for q in replay.episodes(final))
    assert b"friendly_name" not in path.read_bytes()
    assert all(
        r["available"] <= cut["time"] <= cut["frozen"] for cut in cuts for r in readout[: cut["count"]]
    )
    assert cuts[0]["readings"][MIST]["value"] is False
    if scenario in {"dry", "delay"}:
        on = next(r for r in readout if r["entity"] == MIST and r["state"] == "on")
        off = next(
            r for r in readout if r["entity"] == MIST and r["state"] == "off" and not r["baseline"]
        )
        assert commands[0]["time"] < on["observed"] < commands[1]["time"] < off["observed"]
        assert any(row["readings"][POWER]["value"] == 25 for row in cuts)
        assert cuts[-1]["readings"][HUM]["value"] == 57
    elif scenario == "silent":
        assert end_time - commands[0]["time"] >= 7
        assert cuts[-1]["readings"][HUM]["value"] == 39
        assert all(cut["readings"][MIST]["value"] is False for cut in cuts)
    elif scenario == "missing":
        assert cuts[-1]["readings"][HUM]["validity"] == "missing"
    elif scenario == "offline":
        assert cuts[-1]["readings"][MIST]["validity"] == "missing"
    if scenario == "delay":
        assert on["observed"] - commands[0]["time"] >= 5
    print("PASS", scenario, len(cuts), "cuts", len(readout), "samples", flush=True)
    return dict(
        cuts=cuts, events=readout, commands=commands, end=end_time, duplicates_discarded=len(readout)
    )


def run(scenarios):
    policy = Grant(
        SCOPE,
        HOME,
        "unknown",
        (LIVING,),
        tuple((k, "state") for k in CHANNELS),
        ("replay", "state"),
        now(),
        now() + 1800,
        origin="isolated_ha",
    )
    with disposable("air") as core, closing(source(core.broker)) as air:
        with core.running() as ha:
            model = core.setup_air(ha, air)
            core.lab.await_state(ha, POWER, 0)
            graph = graph_for(ha, model)
            reader = core.new_reader(ha)
            print("Core", ha.version, "bindings", len(graph.bindings), flush=True)
            report = dict(
                core=ha.version,
                python=sys.version.split()[0],
                origin=policy.origin,
                channels=sorted(CHANNELS),
                purposes=policy.purposes,
                scenarios={},
                topology=graph.version,
                bindings=[
                    {
                        "entity": b.entity,
                        "registry": b.registry,
                        "node": b.node,
                        "feature": b.feature,
                        "target": b.target,
                        "unit": b.unit,
                        "ttl": b.ttl,
                    }
                    for b in graph.bindings
                ],
                rule_sha256=core.lab.digest(core.folder / "automations.yaml"),
                subscriptions="subscribe_entities",
                collector_role="system-read-only",
                collector_writes=0,
            )
            for key in scenarios:
                report["scenarios"][key] = record(core, ha, reader, air, graph, policy, key)
        report["optional_errors"] = core.warnings()
        return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("runs/capture-air.json"))
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("请选择新的输出路径")
    results = run(["dry"] if args.quick else ["dry", "silent", "offline", "missing", "delay"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as f:
        json.dump(results, f, ensure_ascii=False, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
