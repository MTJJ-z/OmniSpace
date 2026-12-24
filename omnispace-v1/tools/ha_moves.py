"""Exercise both arrival orders while the isolated HA registry changes area."""

from __future__ import annotations

import argparse
import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from .cyd_host import SUBMODULE, build
from .ha_gateway import attach, count, invoke, paired_observer, paused_config, wait_for_config
from .isolated import disposable
from .virtual_gateway import Gateway

ORDERS = ("ha_first", "receipt_first", "natural")


class ScheduledGateway(Gateway):
    """Hold only inbound room settings in RAM, before their normal native processing."""

    def __init__(self, core, binary):
        self.inbox = []
        self.queued = threading.Event()
        self.delaying = False
        super().__init__(core, binary)

    def defer(self):
        with self.lock:
            assert not self.inbox and not self.delaying
            self.queued.clear()
            self.delaying = True

    def _receive(self, client, userdata, message):
        if message.topic == self.prefix + "config":
            with self.lock:
                if self.delaying:
                    self.inbox.append(message)
                    self.queued.set()
                    return
        super()._receive(client, userdata, message)

    def deliver(self):
        if not self.queued.wait(5):
            raise TimeoutError("未收到预期的配置消息")
        with self.lock:
            self.delaying = False
            while self.inbox:
                super()._receive(self.client, None, self.inbox.pop(0))
            self.check()


def describe(events, order, room):
    [tx] = [e for e in events if e["kind"] == "config"]
    [hold, release] = [e for e in events if e["kind"] == "config_ack"]
    [waiting, ready] = [e for e in events if e["kind"] == "read"]
    [attempt] = [e for e in events if e["kind"] == "service"]
    assert not any(e["kind"] == "cmd" for e in events)
    assert waiting["area"] == ready["area"] == tx["room"] == room
    assert waiting["states"]["ready"] == "off" and ready["states"]["ready"] == "on"
    assert attempt["outcome"] == "blocked"
    assert tx["revision"] == hold["revision"] == release["revision"]
    assert tx["boot"] == hold["boot"] == release["boot"]
    assert hold["held"] and not hold["release"] and not hold["error"]
    assert release == hold | dict(held=False, release=True, t=release["t"])
    return dict(
        room=room,
        revision=tx["revision"],
        order=order,
        boot=tx["boot"],
        received=tx["t"],
        held=hold["t"],
        blocked=attempt["t"],
        waiting=waiting["t"],
        released=release["t"],
        ready=ready["t"],
        ack_sequence=release["seq"],
        operation=attempt["op"],
        outcome=attempt["outcome"],
        before=waiting["states"]["ready"],
        after=ready["states"]["ready"],
        registry=ready["registry"],
    )


def verify(report):
    if not __debug__:
        raise RuntimeError("需要启用断言")
    assert set(report) == set(
        "core submodule simulated physical moves commands led ir observations".split()
    )
    assert report["observations"] == "system-read-only"
    assert report["core"] == "2026.12.2" and report["submodule"] == SUBMODULE
    assert report["simulated"] is True and report["physical"] is False
    assert all(type(report[k]) is int and report[k] == 0 for k in ("commands", "led", "ir"))
    rows = report["moves"]
    assert 0 < len(rows) <= 144 and len(rows) % len(ORDERS) == 0
    last_rev = last_seq = previous = 0
    for i, x in enumerate(rows):
        clocks = ("received", "held", "blocked", "waiting", "released", "ready")
        assert set(x) == set(
            "room revision order boot ack_sequence operation outcome before after registry".split()
        ) | set(clocks)
        assert all(type(x[k]) in (int, float) and math.isfinite(x[k]) for k in clocks)
        assert all(type(x[k]) is int for k in ("revision", "ack_sequence", "boot", "registry"))
        assert x["operation"] == "ir" and x["outcome"] == "blocked"
        assert x["registry"] == 17 and x["before"] == "off" and x["after"] == "on"
        assert x["order"] == ORDERS[i % len(ORDERS)]
        assert x["room"] == ("主卧" if i % 2 else "书房")
        assert x["boot"] == 1 and x["revision"] > last_rev and x["ack_sequence"] > last_seq
        assert previous <= x["received"] <= x["held"] <= x["released"] <= x["ready"]
        assert previous <= x["waiting"] <= x["blocked"] <= x["released"]
        if x["order"] == "ha_first":
            assert x["blocked"] <= x["received"]
        elif x["order"] == "receipt_first":
            assert x["held"] <= x["waiting"]
        previous = x["ready"]
        last_rev = x["revision"]
        last_seq = x["ack_sequence"]
    return dict(
        moves=len(rows),
        per_order=len(rows) // len(ORDERS),
        observed_before_ack=sum(x["waiting"] < x["held"] for x in rows),
        rejected=len(rows),
        commands=report["commands"],
        max_ms=round(max(x["ready"] - min(x["received"], x["waiting"]) for x in rows) * 1000, 2),
    )


def run(binary, rounds):
    if not __debug__:
        raise RuntimeError("需要启用断言")
    if not 1 <= rounds <= 48:
        raise ValueError("测试轮数应在 1 到 48 之间")
    with (
        disposable("gateway") as core,
        core.running() as ha,
        closing(ScheduledGateway(core, binary)) as gw,
    ):
        bedroom = attach(gw, ha)
        study = ha.call("config/area_registry/create", name="书房")["area_id"]
        rows = []
        with closing(core.new_reader(ha)()) as reader, ThreadPoolExecutor(max_workers=1) as worker:
            obs = paired_observer(gw, ha, reader)
            for i, order in enumerate(ORDERS * rounds):
                room, area = ("主卧", bedroom) if i % 2 else ("书房", study)
                start = len(gw.snapshot())
                with paused_config(gw, room):
                    if order == "ha_first":
                        gw.defer()
                    obs.move(area)
                    if order == "receipt_first":
                        wait_for_config(gw, start, room, held=True)
                    obs.read("changing", ready="off", online="on", led="unavailable")
                    assert invoke(gw, ha)[0] == "blocked"
                    if order == "ha_first":
                        delivered = worker.submit(gw.deliver)
                if order == "ha_first":
                    delivered.result()
                obs.read("confirmed", ready="on", online="on", led="off")
                rows.append(describe(gw.snapshot()[start:], order, room))
                assert count(gw) == 0 and gw.unit.calls == (0, 0)
        return dict(
            core=ha.version,
            submodule=SUBMODULE,
            simulated=True,
            physical=False,
            observations="system-read-only",
            moves=rows,
            commands=count(gw),
            led=gw.unit.calls[0],
            ir=gw.unit.calls[1],
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("需要启用断言")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--headers", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=20)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("请指定新的结果文件")
    with build(args.headers.resolve()) as binary:
        report = run(binary, args.rounds)
    summary = verify(report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as f:
        json.dump(report, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")
    print(json.dumps(summary, indent=2))
