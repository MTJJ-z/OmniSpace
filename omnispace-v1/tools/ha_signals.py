"""Check that ambient activity never activates the isolated bedroom trial."""

from __future__ import annotations

import argparse
import json
import select
import sys
import time
from contextlib import closing
from pathlib import Path

from omni.journal import Collector
from omni.world import BATH

from .bed_trial import gate as g
from .ha_bed import Trial
from .isolated import disposable
from .signal_log import Journal, deletion, grant
from .virtual_bed import Devices
from .virtual_signals import CHANNELS, HUM, INITIAL, KITCHEN, LAMP, OUTSIDE, PIR, WATER, Fixture


class Checks:
    def __init__(self, ha, rig, journal, seconds):
        self.ha = ha
        self.rig = rig
        self.journal = journal
        self.seconds = seconds
        self.group = ""
        self.expected = (0, 0)

    def step(self, name, proof=None):
        row = self.journal.cut(self.group, name, proof=proof)
        audit = row["audit"]
        count = (audit["tasks"], audit["commands"])
        assert count == self.expected, (row["id"], count, self.expected)
        print(row["id"], self.group, name, "v" + str(row["version"]), *count, flush=True)
        return row

    def send(self, key, value):
        self.rig.emit(key, value)
        update = self.journal.receive()
        assert set(update) == {key}, update
        f = CHANNELS[key]
        row = self.step(f)
        assert row["facts"][f]["value"] == value
        assert row["facts"][f]["validity"] == "valid"

    def outside(self, key, value):
        self.rig.emit(key, value)
        self.rig.verify(self.ha, key, value)
        self.journal.fence()
        # No reading, address or attributes from the excluded channel are logged.
        self.step("excluded", dict(fixture_verified=True, reader_pong=True))

    def observe(self, seconds):
        # Verify the full absence of intermediate state changes at the reader.
        until = time.monotonic() + seconds
        while (left := until - time.monotonic()) > 0:
            ready, _, _ = select.select([self.journal.client.ws.sock], [], [], min(left, 2))
            assert not ready, "unexpected subscription traffic"
            assert self.ha.call("get_config")["state"] == "RUNNING"
            self.journal.fence()

    def start(self):
        def prime():
            for key, value in INITIAL.items():
                self.rig.emit(key, value)
                self.rig.verify(self.ha, key, value)

        got = self.journal.start(self.rig.graph(self.ha, 1), prime)
        assert set(got) == set(INITIAL)
        self.group = "hands"
        row = self.step("baseline")
        assert all(row["facts"][CHANNELS[k]]["value"] == v for k, v in INITIAL.items())

    def passive(self):
        self.start()
        for key, v in ((PIR, True), (WATER, True), (HUM, 49), (WATER, False), (PIR, False), (HUM, 48)):
            self.send(key, v)

        self.group = "lamp"
        self.step("check")
        self.send(LAMP, True)
        self.send(LAMP, False)

        self.group = "kitchen"
        self.step("check")
        self.outside(OUTSIDE, True)
        self.outside(OUTSIDE, False)

        self.group = "steam"
        self.step("check")
        self.send(PIR, True)
        self.send(WATER, True)
        before = time.monotonic()
        for humidity in (55, 61, 72, 78, 84):
            self.observe(self.seconds / 5)
            self.send(HUM, humidity)
        assert time.monotonic() - before >= self.seconds
        self.send(WATER, False)
        self.send(PIR, False)
        self.send(HUM, 70)
        self.journal.fence()

    def disconnect(self):
        log = self.journal
        self.group = "gap"
        self.step("check")
        since = log.stop()
        self.rig.emit(WATER, True)
        self.rig.verify(self.ha, WATER, True)
        log.writer.gap("disconnect", since, time.time())
        row = self.step("disconnected")
        assert all(x["validity"] == "gap" for x in row["facts"].values())
        assert log.start(self.rig.graph(self.ha, 2)) == {}
        row = self.step("resync")
        assert all(x["validity"] == "missing" for x in row["facts"].values())
        self.send(WATER, False)
        self.send(HUM, 56)
        self.send(PIR, True)
        self.send(PIR, False)
        self.send(LAMP, True)
        self.send(LAMP, False)

    def moves(self):
        log = self.journal
        self.group = "moved"
        self.step("check")
        for version, room in ((3, KITCHEN), (4, BATH)):
            since = log.stop()
            self.rig.move(self.ha, WATER, room)
            graph = self.rig.graph(self.ha, version, room)
            log.writer.gap("identity", since, time.time())
            assert log.start(graph) == {}
            assert (WATER in log.feed.reader.addresses) == (room == BATH)
            row = self.step("moved" if room == KITCHEN else "returned")
            assert row["facts"]["water"]["validity"] == "missing"
            if room == KITCHEN:
                self.outside(WATER, True)
            else:
                self.send(WATER, False)
        self.send(PIR, True)
        self.send(PIR, False)
        self.send(LAMP, True)
        self.send(LAMP, False)
        self.send(HUM, 53)

    def explicit(self):
        bed = self.rig.bed
        self.group = "explicit"
        bed.reset(self.ha)
        self.step("check")
        self.send(PIR, True)
        self.send(WATER, True)
        self.send(HUM, 65)
        self.journal.fence()
        assert not bed.commands
        trial = Trial(self.ha, bed, 1, "explicit")
        assert trial.choice == "ready"
        snap = trial.log["snapshot"]
        self.expected = (1, 0)
        self.step(
            "explicit",
            dict(
                task=trial.case,
                action=trial.plan["action"],
                permission=trial.plan["mode"],
                temperature=snap["temperature"]["value"],
                occupied=snap["occupied"]["value"],
                mode=snap["mode"]["value"],
                planned_at=snap["timestamp"],
                setpoint=trial.plan["setpoint"],
                version=trial.plan["version"],
            ),
        )
        review = trial.check("sent")
        (cmd,) = trial.sent(1)
        self.expected = (1, 1)
        self.step("sent", dict(reviewed=review["at"], **cmd))
        trial.check("duplicate")
        self.step("duplicate", dict(result=trial.records[-1]["result"]))

        self.group = "takeover"
        off = bed.report(self.ha, g.AC, "off", cause="manual", target=20)
        trial.check("takeover")
        self.step(
            "takeover",
            dict(
                mode=off["state"],
                cause=off["attributes"]["cause"],
                sampled=off["attributes"]["sampled"],
                result=trial.records[-1]["result"],
            ),
        )
        self.send(WATER, False)
        self.send(WATER, True)
        self.send(HUM, 69)
        trial.set("begin", "already_started")
        trial.check("takeover")
        self.step(
            "repeat",
            dict(begin=trial.log["controls"][-1]["status"], review=trial.records[-1]["result"]),
        )
        self.send(WATER, False)
        self.send(PIR, False)
        trial.end("takeover", 1)


def run(quick=False):
    seconds = 1 if quick else 65
    with disposable("bed") as core, closing(Devices(core)) as bed:
        with core.running() as ha:
            print("HA", ha.version, "loopback", core.loopback_checks, flush=True)
            rig = Fixture(bed)
            rig.setup(ha)
            login = core.new_reader(ha)
            with Collector(core.folder / "signals.db", grant("ambient"), time.time) as writer:
                log = Journal(writer, login, rig)
                try:
                    scenario = Checks(ha, rig, log, seconds)
                    scenario.passive()
                    scenario.disconnect()
                    scenario.moves()
                    scenario.explicit()
                    result = log.finalize()
                finally:
                    log.stop()

            def fresh():
                rig.emit(HUM, 51)
                rig.verify(ha, HUM, 51)

            wipe = deletion(core, rig, login, rig.graph(ha, 1), fresh)
            final = rig.audit()
            assert final["commands"] == final["tasks"] == 1
            result.update(
                origin="isolated_ha",
                core=ha.version,
                python=sys.version.split()[0],
                schema=1,
                hold_seconds=seconds,
                real_devices=0,
                external_messages=0,
                loopback=core.loopback_checks,
                role="system-read-only",
                client_methods={
                    "subscribe_entities": len(result["epochs"]),
                    "ping": sum(e["pings"] for e in result["epochs"]),
                },
                deletion=wipe,
                final=final,
            )
        result.update(optional_errors=core.warnings())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="只核对传输和顺序，缩短持续用水时长")
    parser.add_argument("--out", type=Path, default=Path("runs/ambient.json"))
    args = parser.parse_args()
    if args.out.exists():
        parser.error("请选择新路径")
    result = run(args.quick)
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    print(
        len(result["cuts"]),
        "cuts",
        len(result["events"]),
        "allowed changes",
        result["final"],
        result["deletion"],
    )


if __name__ == "__main__":
    main()
