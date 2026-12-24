"""Stress the result observer in a fresh HA, without access to a household."""

from __future__ import annotations

import argparse
import json
import sys
import time
from contextlib import closing
from pathlib import Path

from . import feedback_protocol as p
from .bed_protocol import source_digest
from .bed_trial import gate as g
from .bed_trial.trace import finish
from .ha_bed import Trial
from .isolated import disposable
from .virtual_bed import Devices, service

GOOD = {g.TEMP: 26, g.IR: "transmitted_only", g.AC: "heat"}
OTHER = {g.TEMP: 22, g.IR: "output_level_only", g.AC: "cool"}


def publish(trial, key, *, different=False, foreign=False, at=None):
    value = (OTHER if different else GOOD)[key]
    target = (23 if different else 26) if key == g.AC else None
    cause = "independent" if key == g.TEMP else trial.case
    if foreign or (different and key == g.AC):
        cause = "B000"
    serial = trial.bed.publish(key, value, target=target, cause=cause, sampled=at)
    state = trial.bed.wait(trial.ha, key, serial, value, target)
    return state["attributes"]["sampled"]


def reader_check(reader, task):
    with closing(reader()) as guest:
        try:
            ack = service(guest, "evidence", task=task)
        except ValueError as exc:
            err = exc.args[0]
            assert err["code"] == "unauthorized" or err == {
                "code": "home_assistant_error",
                "message": "Unauthorized",
            }
            return "unauthorized"
        assert ack == {"result": "not_owner"}
        return "not_owner"


def exercise(ha, bed, reader, index, condition, channel):
    name = p.label(condition, channel)
    key = p.CHANNELS.get(channel)
    bed.reset(ha)
    trial = Trial(ha, bed, index + 1, name)
    assert trial.choice == "ready"
    assert service(ha, "evidence", task=trial.case) == {"result": "not_current"}
    trial.check("sent")
    bed.core.lab.wait(lambda: len(bed.commands) == trial.offset + 1)
    [cmd] = trial.sent(1)
    deadline = cmd["received"] + p.WINDOW
    trial.log["deadline"] = deadline
    trial.log["condition"] = condition
    trial.log["channel"] = channel
    trial.log["cross_task"] = service(ha, "evidence", task="B999")
    assert trial.log["cross_task"] == {"result": "not_current"}
    if reader is not None:
        trial.log["reader"] = reader_check(reader, trial.case)
    terminal = None

    def capture(kind):
        nonlocal terminal
        assert terminal is None
        status = trial.observe(kind)
        terminal = finish(status, trial.log["events"][-1]["at"], deadline)
        return status

    initial = capture("command")
    assert not initial["device"] and not initial["ir"] and initial["reached"] is None
    previous = earlier = None
    if condition in p.ARRIVALS:
        earlier = time.time()
        previous = publish(
            trial, key, different=condition not in ("echo", "cause"), foreign=condition == "cause"
        )
        assert cmd["received"] < earlier < previous
        capture("precursor")
        assert terminal is None
    elif condition in ("move", "return"):
        bed.move(ha, key, "bed2")
        if condition == "return":
            bed.move(ha, key, "master")
    elif condition == "early_manual":
        bed.report(ha, g.AC, "off", target=26, cause="manual")
    elif condition in p.CONTROLS:
        trial.set(condition)
        if condition == "pause":
            trial.set("resume", "resumed")
        if condition == "revoke":
            # A subsequent command must not relax the revocation.
            trial.set("takeover", "revoke")

    # The rig publishes ordinary-looking successes even if task access has
    # ended. Only the test owner drives it. No such readings may appear in
    # the cancelled task, which gets just its stop reason.
    recover = condition in ("fresh", "cause")
    for current in (g.IR, g.AC, g.TEMP):
        if key == g.IR and recover and current == g.TEMP:
            continue
        when = (earlier if condition == "late" else previous) if current == key else None
        publish(trial, current, at=when)
    capture("after")
    if recover:
        assert terminal is None
        assert publish(trial, key) > previous
        if key == g.IR:
            publish(trial, g.TEMP)
        capture("new_sample")

    if terminal is None:
        assert condition in ("late", "collision") and key in (g.AC, g.TEMP)
        trial.observe_until(deadline)
        capture("deadline")
    assert terminal and terminal["result"] == p.terminal(condition, channel), (name, terminal)
    assert finish(trial.log["events"][-1]["status"], deadline + 1, deadline, terminal) is terminal
    trial.log["notices"] = terminal["notices"]
    check = "duplicate"
    if condition in p.CONTROLS:
        check = "takeover" if condition == "early_manual" else condition
    again = trial.check(check)
    if condition in p.CONTROLS:
        assert not set(again) - {"result", "at"}
    trial.set("begin", "already_started")
    case = trial.end(terminal["result"], 1)
    if condition == "move":
        bed.move(ha, key, "master")
    return case


def run(pilot=False):
    if not __debug__:
        raise RuntimeError("需要检查断言")
    cases = []
    with disposable("bed") as core, closing(Devices(core)) as bed:
        with core.running() as ha:
            bed.setup(ha)
            reader = core.new_reader(ha)
            version = ha.version
            print("Core", version, "pilot", pilot, flush=True)
            ha.close()
            for i, (condition, channel) in enumerate(p.trials(pilot)):
                with closing(core.client()) as who:
                    cases.append(exercise(who, bed, reader if not i else None, i, condition, channel))
            bed.barrier()
            assert len(cases) == len(bed.commands)
        assert core.loopback_checks == ["pending"]
        return dict(
            schema=p.VERSION,
            origin="isolated_ha",
            scope="virtual_mqtt",
            role="test_owner",
            pilot=pilot,
            sources=source_digest(feedback=True),
            core=version,
            python=sys.version.split()[0],
            loopback=core.loopback_checks,
            real_devices=0,
            external_messages=0,
            seconds=p.WINDOW,
            optional_errors=core.warnings(),
            cases=cases,
            commands=len(bed.commands),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true", help="开发抽查，省去需要等待的试验")
    parser.add_argument("--out", type=Path, default=Path("runs/feedback.json"))
    args = parser.parse_args()
    if args.out.exists():
        parser.error("请指定新的输出路径")
    doc = run(args.pilot)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as fp:
        json.dump(doc, fp, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        fp.write("\n")
    print(len(doc["cases"]), "trials", doc["commands"], "commands")


if __name__ == "__main__":
    main()
