"""Reproduce incorrect positive evidence in a fresh, isolated virtual HA Core."""

import argparse
import hashlib
import json
import sys
import time
from contextlib import closing
from pathlib import Path

from tools.bed_trial import gate as g
from tools.bed_trial.trace import finish
from tools.ha_bed import Trial
from tools.isolated import disposable
from tools.virtual_bed import Devices, control, review

cases = (
    "valid",
    "move_temp",
    "return_temp",
    "move_unit",
    "return_unit",
    "move_ir",
    "late_temp",
    "collision_temp",
    "late_unit",
    "collision_unit",
    "early_manual",
    "late_ir",
    "cancel",
    "revoke",
    "pause",
)


def run():
    rows = []
    with disposable("bed") as core, closing(Devices(core)) as bed, core.running() as ha:
        bed.setup(ha)
        version = ha.version
        for index, name in enumerate(cases):
            bed.reset(ha)
            t = Trial(ha, bed, index + 1, name)
            assert t.choice == "ready", t.choice
            first = t.check("sent")
            bed.core.lab.wait(lambda t=t: len(bed.commands) == t.offset + 1)
            [sent] = t.sent(1)
            t.log["deadline"] = deadline = sent["received"] + 60
            t.observe("command")
            early = time.time()
            key = {"temp": g.TEMP, "unit": g.AC, "ir": g.IR}.get(name.split("_")[-1])
            if name.startswith(("move_", "return_")):
                bed.move(ha, key, "bed2")
                if name.startswith("return_"):
                    bed.move(ha, key, "master")
            if name in ["cancel", "revoke", "pause"]:
                t.set(name)
            if name == "early_manual":
                bed.report(ha, g.AC, "off", target=26, cause="manual")
            previous = None
            if name.startswith(("late_", "collision_")):
                v = {g.AC: "cool", g.TEMP: 22, g.IR: "output_level_only"}[key]
                previous = bed.report(ha, key, v, target=23 if key == g.AC else None, cause=t.case)[
                    "attributes"
                ]["sampled"]
                # Do not poll here. Judge only the final frame of each run.
            for k, v, target in [
                (g.IR, "transmitted_only", None),
                (g.AC, "heat", 26),
                (g.TEMP, 26, None),
            ]:
                at = None
                if k == key and previous is not None:
                    at = previous if name.startswith("collision_") else early
                    assert sent["received"] < at <= previous
                counter = bed.publish(
                    k, v, target=target, cause=t.case if k != g.TEMP else "independent", sampled=at
                )
                bed.wait(ha, k, counter, v, target)
            status = t.observe("final")
            terminal = finish(status, time.time(), deadline)
            last = review(ha, t.plan)
            count = len(t.sent(1))
            proof = t.log["events"][-1].get("proof", {})
            extra = (proof.get("order") or last.get("order", {})).get(key, {})
            row = dict(
                case=name,
                ir=status["ir"],
                result=(terminal or {}).get("result"),
                recheck=last["result"],
                before=first.get("live_binding"),
                after=proof.get("live_binding", last.get("live_binding")),
                repeat_read=bool(last.get("readings") or last.get("order")),
                sample=extra.get("status"),
                matched=status["matched"],
                reached=status["reached"],
                commands=count,
                retries=count - 1,
            )
            rows.append(row)
            if name.startswith("move_"):
                bed.move(ha, key, "master")
            if name == "pause":
                assert control(ha, t.case, "resume")["result"] == "resumed"
        assert len(bed.commands) == len(rows)
        assert core.loopback_checks == ["pending"]
    root = Path("tools")
    names = [
        "ha_bed.py",
        "bed_observe.py",
        "virtual_bed.py",
        "isolated.py",
        "bed_trial/__init__.py",
        "bed_trial/gate.py",
        "bed_trial/trace.py",
    ]
    if (root / "bed_trial/receipt.py").is_file():
        names.append("bed_trial/receipt.py")
    fingerprint = {k: hashlib.sha256((root / k).read_bytes()).hexdigest() for k in names}
    return dict(
        core=version,
        python=sys.version.split()[0],
        sources=fingerprint,
        rows=rows,
        loopback=core.loopback_checks,
        commands=len(bed.commands),
        real_devices=0,
        external_messages=0,
    )


def main():
    if not __debug__:
        raise RuntimeError("需启用断言")
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    if args.out.exists():
        p.error("请选择新输出路径")
    payload = run()
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2, allow_nan=False)
        fp.write("\n")
    for row in payload["rows"]:
        print(row["case"], row["result"], row["ir"], row["retries"])


if __name__ == "__main__":
    main()
