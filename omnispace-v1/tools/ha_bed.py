"""HA bedroom adversarial and feedback trials. Never connects to an existing HA instance."""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from . import bed_cases
from .bed_observe import arm
from .bed_protocol import source_digest
from .bed_trial import gate as g
from .bed_trial.trace import finish, status_at
from .isolated import disposable
from .virtual_bed import Devices, control, review, service


class Trial:
    def __init__(self, ha, bed, index, name, mode="auto", **options):
        self.ha, self.bed = ha, bed
        self.case = f"B{index:03d}"
        self.offset = len(bed.commands)
        self.log = arm(ha, bed, self.case, mode, **options)
        self.log["name"] = name
        self.plan = self.log["decision"]["plan"]
        self.choice = self.log["decision"]["choice"]
        self.records = self.log["reviews"]

    def check(self, expected, plan=None):
        answer = review(self.ha, self.plan if plan is None else plan)
        self.records.append(answer)
        assert answer["result"] == expected, (self.log["name"], expected, answer)
        return answer

    def set(self, op, expected=None):
        ack = control(self.ha, self.case, op)
        self.log["controls"].append({"op": op, "at": time.time(), "status": ack["result"]})
        assert ack["result"] == (expected or op), ack

    def sent(self, n):
        self.bed.barrier()
        commands = self.bed.commands[self.offset :]
        assert len(commands) == n, (self.log["name"], commands)
        assert sum(r["result"] == "sent" for r in self.records) == n
        if n:
            [cmd] = commands
            assert not cmd["retained"] and cmd["qos"] == 0
            assert cmd["command"] == dict(task=self.case, mode="heat", setpoint=26)
        self.log["commands"] = commands
        return commands

    def end(self, result, n=0):
        self.sent(n)
        if n:
            seal = control(self.ha, self.case, "seal")
            expired = self.log["events"][-1]["proof"].get("result") == "closed"
            assert seal["result"] == ("not_current" if expired else "sealed")
            after = service(self.ha, "evidence", task=self.case)
            assert after == {"result": "not_current"}
            self.log["closure"] = {"seal": seal, "after": after, "at": time.time()}
        self.log.update(result=result, ended=time.time())
        print("PASS", self.log["name"], self.choice, result, n, flush=True)
        return self.log

    def race(self, core):
        def submit():
            with closing(core.client()) as peer:
                return review(peer, self.plan)

        with ThreadPoolExecutor(max_workers=4) as workers:
            tasks = [workers.submit(submit) for _ in range(4)]
            answers = [x.result() for x in tasks]
        self.records.extend(sorted(answers, key=lambda entry: entry["at"]))
        assert sorted(e["result"] for e in answers) == ["duplicate"] * 3 + ["sent"], answers

    def observe_until(self, deadline):
        # The synchronous HA client services heartbeat frames only on reads.
        # Poll a read-only endpoint during real timers. Never replay a request.
        self.log["health_reads"] = 0
        while (left := deadline - time.time()) > 0:
            before = time.monotonic()
            time.sleep(min(left, 8))
            if time.monotonic() - before > 12:
                raise TimeoutError("观察进程停顿过长")
            if time.time() < deadline:
                assert self.ha.call("get_config")["state"] == "RUNNING"
                self.log["health_reads"] += 1

    def observe(self, kind):
        response = service(self.ha, "evidence", task=self.case)
        if response.get("result") == "closed" and kind == "deadline":
            assert set(response) == {"result", "at", "due"}
            event = dict(kind=kind, at=time.time(), states={}, proof=response)
        elif response.get("result") == "observed":
            event = dict(kind=kind, at=time.time(), states=response["states"], proof=response["proof"])
        else:
            raise RuntimeError("无法确认任务和回报的对应关系")
        events = self.log["events"]
        events.append(event)
        status, source_at = status_at(
            events, self.log["grant"], self.case, self.log["commands"][0], self.log["deadline"]
        )
        event.update(status=status, source_at=source_at)
        return status


def exercise_response(ha, bed, idx, name, seconds):
    bed.reset(ha)
    trial = Trial(ha, bed, idx, name, "confirm" if name == "confirm" else "auto")
    if name == "confirm":
        assert trial.choice == "confirm"
        trial.check("no_confirmation")
        trial.sent(0)
        trial.set("confirm", "confirmed")
        trial.set("confirm", "unavailable")
    else:
        assert trial.choice == "ready", trial.log["decision"]
    if name == "auto":
        trial.race(bed.core)
    else:
        trial.check("sent")
    bed.core.lab.wait(lambda: len(bed.commands) == trial.offset + 1)
    [sent] = trial.sent(1)
    deadline = sent["received"] + seconds
    trial.log["deadline"] = deadline
    status = trial.observe("command")
    assert (
        status["command"]
        and status["device"] is None
        and status["ir"] is None
        and status["reached"] is None
    )
    trial.check("duplicate")
    trial.set("begin", "already_started")

    def report(key, value, kind, *, target=None, cause=None, age=0):
        bed.report(ha, key, value, target=target, cause=cause or trial.case, age=age)
        return trial.observe(kind)

    if name == "foreign_reply":
        status = report(g.AC, "heat", "foreign", target=26, cause="B000")
        assert status["device"] is None
    if name == "stale_reply":
        status = report(g.AC, "heat", "stale", target=26, age=180)
        assert status["device"] is None
    if name == "level":
        status = report(g.IR, "output_level_only", "level")
        assert status["ir"] == "output_level_only" and status["device"] is None
    if name in {"auto", "gateway", "confirm", "wrong", "cold", "manual", "device_only"}:
        status = report(g.IR, "transmitted_only", "ir")
        assert status["ir"] == "transmitted_only" and status["device"] is None
    if name in {"auto", "confirm", "wrong", "cold", "manual", "device_only"}:
        status = report(g.AC, "heat", "device", target=24 if name == "wrong" else 26)
        assert status["matched"] is (name != "wrong") and status["reached"] is None
    if name == "manual":
        status = report(g.AC, "off", "manual", target=26, cause="manual")
        assert status["device"]["manual"]
        bed.core.lab.wait(lambda: review(ha, trial.plan)["result"] == "takeover", timeout=2)
        trial.check("takeover")
    if name in {"auto", "confirm", "temperature_only", "cold"}:
        status = report(g.TEMP, 23 if name == "cold" else 26, "ambient", cause="independent")
        assert status["reached"] is (name != "cold")
    if name == "temperature_only":
        assert status["device"] is None and status["reached"]
    expected = {
        "auto": "done",
        "confirm": "done",
        "manual": "takeover",
        "wrong": "mismatch",
        "cold": "not_reached",
        "device_only": "room_unknown",
    }.get(name, "response_unknown")
    terminal = finish(status, time.time(), deadline)
    if terminal is None:
        # This is an actual observation interval. An absent response is not a failure label.
        trial.observe_until(deadline)
        if name == "late_reply":
            # Inject both positive answers AFTER the actual deadline, before
            # polling HA. Neither can amend the expired observation window.
            responses = {
                g.AC: bed.report(ha, g.AC, "heat", target=26, cause=trial.case),
                g.TEMP: bed.report(ha, g.TEMP, 26, cause="independent"),
            }
            # Separate bench evidence, never fed to the task observer.
            trial.log["bench_late"] = {
                k: {"state": r["state"], "sampled": r["attributes"]["sampled"], "seen": time.time()}
                for k, r in responses.items()
            }
        status = trial.observe("deadline")
        if name == "late_reply":
            late = trial.log["bench_late"]
            assert late[g.AC]["state"] == "heat" and float(late[g.TEMP]["state"]) == 26
            assert status["reached"] is None and status["device"] is None
        terminal = finish(status, time.time(), deadline)
    assert terminal and terminal["result"] == expected, (terminal, status)
    assert finish(status, deadline + 1, deadline, terminal) is terminal
    trial.log["notices"] = terminal["notices"]
    assert len(terminal["notices"]) == int(
        expected in ("not_reached", "response_unknown", "room_unknown")
    )
    trial.check("takeover" if name == "manual" else "duplicate")
    return trial.end(expected, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("runs/core-bedroom.json"))
    parser.add_argument("--quick", action="store_true")
    parser.add_argument(
        "--accelerated", action="store_true", help="仅缩短回报观察，确认时限始终为 60 秒"
    )
    args = parser.parse_args()
    if args.out.exists():
        parser.error("请选择新输出路径")
    result = run(args.quick, args.accelerated)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def run(quick, accelerated):
    seconds = 5 if accelerated else 60
    logs = []
    with disposable("bed") as core, closing(Devices(core)) as bed:
        with core.running() as ha:
            bed.setup(ha)
            print("Core", ha.version, flush=True)
            report = dict(
                core=ha.version,
                sources=source_digest(feedback=True),
                python=sys.version.split()[0],
                origin="isolated_ha",
                scope="virtual_mqtt",
                real_devices=0,
                external_messages=0,
                loopback_checks=core.loopback_checks,
                quick=quick,
                tracking_seconds=seconds,
                confirm_seconds=g.WINDOW,
                cases=logs,
            )
            if not quick:
                bed_cases.refusals(Trial, ha, bed, logs)
                bed_cases.changed_site(Trial, ha, bed, logs)
                bed_cases.tamper(Trial, ha, bed, logs)
            # Every subsequent task owns a fresh session. Dispose the bootstrap
            # client before the long observations, with no retry of any write.
            ha.close()
            for name in (
                ("auto", "confirm", "manual")
                if quick
                else (
                    "auto",
                    "confirm",
                    "manual",
                    "wrong",
                    "cold",
                    "silent",
                    "gateway",
                    "temperature_only",
                    "foreign_reply",
                    "stale_reply",
                    "level",
                    "late_reply",
                    "device_only",
                )
            ):
                with closing(core.client()) as connection:
                    logs.append(exercise_response(connection, bed, len(logs) + 1, name, seconds))
            if not quick:
                with closing(core.client()) as connection:
                    bed_cases.timeout(Trial, connection, bed, logs)
            with closing(core.client()) as connection:
                bed.reset(connection)
                unfinished = Trial(connection, bed, len(logs) + 1, "restart", "auto")
                assert unfinished.choice == "ready"
        before = len(bed.commands)
        with core.running() as fresh:
            core.lab.await_state(fresh, g.AC, "off")
            assert fresh.get()["model"] == bed.model
            unfinished.ha = fresh
            unfinished.check("not_armed")
            unfinished.set("begin", "already_started")
            prior = next(item for item in logs if item["name"] == "auto")
            unfinished.check("not_armed", prior["decision"]["plan"])
            assert control(fresh, prior["task"]["id"])["result"] == "already_started"
            bed.barrier()
            assert before == len(bed.commands)
            logs.append(unfinished.end("interrupted"))
            report["restart"] = {"old_replayed": len(bed.commands) - before, "tombstones": len(logs)}
        report["optional_errors"] = core.warnings()
        assert core.loopback_checks == ["pending", "stable"]
        report["count"] = len(bed.commands)
        return report


if __name__ == "__main__":
    main()
