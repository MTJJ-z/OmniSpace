"""Reproduce competing and out-of-order HA readings on isolated MQTT fixtures."""

from __future__ import annotations

import argparse
import json
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .bed_protocol import source_digest
from .bed_trial import gate as g
from .ha_bed import Trial
from .isolated import disposable
from .order_protocol import ORDER_SEED, schedule
from .virtual_bed import Devices, review

# All trials end up with the same visible HA states. Sample clocks, instrument
# values at the same instant, and registry history distinguish their safety.
CHANGES = {g.TEMP: (26, 22), g.PIR: ("ON", "OFF"), g.AC: ("heat", "off")}


def publish(ha, bed, key, value, sampled=None):
    target = 20 if key == g.AC else None
    number = bed.publish(key, value, target=target, sampled=sampled)
    row = bed.wait(ha, key, number, value, target)
    attrs = row["attributes"]
    return dict(
        serial=number,
        sampled=attrs["sampled"],
        reported=datetime.fromisoformat(row["last_updated"]).timestamp(),
        seen=time.time(),
        state=row["state"],
        setpoint=attrs.get("temperature"),
    )


def observe(ha, bed, key, profile):
    unsafe, safe = CHANGES[key]
    if profile in ("moved", "restored"):
        samples = [publish(ha, bed, key, safe)]
        start = time.time()
        away = bed.move(ha, key, "bed2")
        middle = time.time()
        back = bed.move(ha, key, "master")
        end = time.time()
        assert away["area_id"] == "bed2" and back["area_id"] == "master"
        if profile == "restored":
            bed.reset(ha)
            samples.append(publish(ha, bed, key, safe))
        return samples, dict(start=start, away=middle, returned=end)
    # Re-deliver the actual safe sample from this trial's reset. Subtracting
    # a fixed lag could accidentally cross a previous trial's room change.
    earlier = bed.states(ha)[key]["attributes"]["sampled"] if profile == "late" else None
    first = publish(ha, bed, key, safe if profile == "echo" else unsafe)
    at = None if profile == "fresh" else earlier if earlier is not None else first["sampled"]
    second = publish(ha, bed, key, safe, at)
    samples = [first, second]
    if profile == "recovered":
        samples.append(publish(ha, bed, key, safe))
    return samples, None


def check(ha, bed, trial, *, repeated=False):
    answer = review(ha, trial.plan)
    trial.records.append(answer)
    if answer["result"] == "sent":
        bed.core.lab.wait(lambda: len(bed.commands) > trial.offset, 3)
    bed.barrier()
    if repeated:
        assert set(answer) == {"result", "at"}
        return dict(**answer, verified=time.time(), count=len(bed.commands) - trial.offset)
    return dict(
        result=answer["result"],
        at=answer["at"],
        verified=time.time(),
        version=answer["live_binding"],
        since=answer["binding_since"],
        identity_changed=answer["identity_changed"],
        targets=answer["units"],
        order=answer["order"],
        types=answer["types"],
        readings={k: answer["readings"][k] for k in g.ORDERED},
        count=len(bed.commands) - trial.offset,
    )


def test_case(ha, bed, n, cycle, key, profile):
    bed.reset(ha)
    preceding = profile in ("before", "moved", "restored")
    if preceding:
        samples, move = observe(ha, bed, key, profile)
    trial = Trial(ha, bed, n, profile, "confirm")
    assert trial.choice == "confirm" and trial.plan["setpoint"] == 26
    trial.set("confirm", "confirmed")
    if not preceding:
        samples, move = observe(ha, bed, key, profile)
    initial = check(ha, bed, trial)
    # Even if all sensors recover after refusal, the old review must stay closed.
    bed.reset(ha)
    refreshed = publish(ha, bed, key, CHANGES[key][1])
    follow = check(ha, bed, trial, repeated=True)
    grant = trial.log["grant"]
    return dict(
        task=trial.case,
        cycle=cycle,
        key=key,
        profile=profile,
        read=trial.log["read_at"],
        armed=grant["at"],
        expires=grant["expires"],
        version=grant["version"],
        confirmed=trial.log["controls"][-1]["at"],
        samples=samples,
        move=move,
        first=initial,
        refreshed=refreshed,
        follow=follow,
        commands=bed.commands[trial.offset :],
    )


def run(rounds):
    results = []
    with disposable("bed") as core, closing(Devices(core)) as bed, core.running() as ha:
        bed.setup(ha)
        print("HA", ha.version, "local trial", rounds, "rounds", flush=True)
        for cycle, key, profile in schedule(rounds):
            row = test_case(ha, bed, len(results) + 1, cycle, key, profile)
            results.append(row)
            print(
                row["task"],
                g.TAGS[key],
                profile,
                row["first"]["result"],
                row["follow"]["result"],
                len(row["commands"]),
                flush=True,
            )
        bed.barrier()
        assert [c for r in results for c in r["commands"]] == bed.commands
        return dict(
            schema=2,
            origin="isolated_ha",
            core=ha.version,
            python=sys.version.split()[0],
            role="test_owner",
            trigger="explicit",
            mode="confirm",
            room=g.ROOM,
            sources=source_digest(),
            loopback=core.loopback_checks,
            seed=ORDER_SEED,
            rounds=rounds,
            real_devices=0,
            external_messages=0,
            cases=results,
            commands=len(bed.commands),
            optional_errors=core.warnings(),
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--out", type=Path, default=Path("runs/order.json"))
    args = p.parse_args()
    if not 1 <= args.rounds <= 30 or args.out.exists():
        p.error("请选择新路径，轮数须在 1–30 内")
    result = run(args.rounds)
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")
    print(len(result["cases"]), "trials", result["commands"], "commands")


if __name__ == "__main__":
    main()
