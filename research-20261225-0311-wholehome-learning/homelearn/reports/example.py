"""Export selected synthetic days without including a hidden profile or private wishes."""

import argparse
import csv

from homelearn.contracts import DAY, STEP_MIN
from homelearn.loop import read_trace
from homelearn.observations import Timeline
from homelearn.runtime import ROOT, read, save, signature, writing
from homelearn.storage import Public, settings
from homelearn.studies.summary import table_csv
from homelearn.view.pack import sampled


def stamp(tick):
    if tick < 0:
        return ""
    d, slot = divmod(tick, DAY)
    h, m = divmod(slot * STEP_MIN, 60)
    return f"D{d + 1:03d} {h:02d}:{m:02d}"


def packets(data, days):
    names = sorted(data.schema)
    for day in days:
        first = (day - 1) * DAY
        readings = data.table.slice(first, DAY).to_pydict()
        for i in range(DAY):
            tick = first + i
            row = {"sample_time": stamp(tick), "available_time": stamp(readings["received"][i])}
            for k in names:
                ch = data.schema[k]
                v = readings[k][i]
                row[k] = None if v is None else (v / ch.scale if ch.scale != 1 else int(v))
            yield row


def decisions(trace, days):
    for day in days:
        d = trace["days"][day - 1]
        offer = next(
            (
                item["offer"]
                for item in trace["journal"]
                if item["day"] == day - 1 and item["kind"] == "offer"
            ),
            None,
        )
        rule = offer["rule"] if offer else {}
        yield {
            "day": day,
            "observed_at": stamp(d["tick"]),
            "active_version": d["version"],
            "system_mode": d["action"],
            "system_target": d["target"],
            "observable_behavior": d["origin"],
            "user_mode": d["known_mode"],
            "user_setpoint": d["known_target"],
            "proposal_mode": rule.get("mode"),
            "proposal_trigger": rule.get("trigger"),
            "proposal_setpoint": rule.get("target"),
            "weighted_precision": d["precision"],
            "scored_observations": d["tested"],
            "user_reply": d["reply"],
            "adoption_to_date": d["adoption"],
            "next_version": d["next_version"],
        }


def evidence(trace, days):
    for item in trace["journal"]:
        if item["kind"] != "offer" or item["day"] + 1 not in days:
            continue
        for event in trace["journal"]:
            if event["kind"] != "evidence" or event["trial"] != item["trial"]:
                continue
            r = event["item"]
            if r["day"] > item["day"]:
                raise ValueError("future evidence")
            yield {
                "review_day": item["day"] + 1,
                "trial": item["trial"],
                "source_day": r["day"] + 1,
                "source": r["source"],
                "base_weight": r["weight"],
                "support": r["supports"],
                "hypothesis_mode": r["proposed"]["mode"],
                "hypothesis_target": r["proposed"]["target"],
                "observation_mode": r["observed"]["mode"],
                "observation_target": r["observed"]["target"],
            }


def raw_events(public, days):
    for e in public.activity().to_pylist():
        if e["tick"] // DAY + 1 in days:
            yield {
                "sample_time": stamp(e["tick"]),
                "available_time": stamp(e["received"]),
                **{k: e[k] for k in ("object", "attribute", "value", "source", "member")},
            }


def responses(trace, days):
    for r in trace["interventions"]:
        if r["day"] + 1 not in days:
            continue
        for i, values in enumerate(
            zip(r["temperature"], r["power"], r["mode"], r["target"], strict=True)
        ):
            yield {
                "sample_time": stamp(r["tick"] + 1 + i),
                "simulated_temperature": round(values[0], 3),
                "watts": values[1],
                "mode": ("off", "cool", "heat")[values[2]],
                "target": values[3] or None,
            }


def as_of(data, trace, days):
    at = [trace["days"][d - 1]["tick"] for d in days if trace["days"][d - 1]["tick"] >= 0]
    if not at:
        return
    for key, (unit, scale, period, values, ages) in sorted(sampled(data, at).items()):
        for t, v, a in zip(at, values, ages, strict=True):
            yield {
                "decision": stamp(t),
                "channel": key,
                "unit": unit,
                "period_minutes": period * STEP_MIN,
                "last_value": v / scale if a >= 0 else None,
                "sensor_time": stamp(t - a) if a >= 0 else None,
                "received_at": stamp(int(data.received[t - a])) if a >= 0 else None,
                "age_minutes": a * STEP_MIN if a >= 0 else None,
            }


def write_table(file, rows):
    stream = iter(rows)
    first = next(stream, None)
    if first is None:
        with writing(file) as tmp:
            tmp.write_text("", encoding="utf-8")
        return 0
    with writing(file) as tmp, tmp.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=list(first))
        writer.writeheader()
        writer.writerow(first)
        n = 1
        for row in stream:
            writer.writerow(row)
            n += 1
    return n


def export(cohort, key, days, plan="statistics"):
    days = sorted(set(days))
    if not days or min(days) < 1 or max(days) > cohort.days:
        raise ValueError("dates must be 1-based, within the simulated period")
    if not key.startswith("H") or not key[1:].isdigit() or not 1 <= int(key[1:]) <= cohort.homes:
        raise ValueError("invalid household")
    index = int(key[1:]) - 1
    key = cohort.key(index)
    if plan not in read(ROOT / "configs" / "loops.json"):
        raise ValueError("unknown replay")
    expanded = cohort.path / "exploratory" / "expanded.json"
    folder = read(expanded)["sources"][plan] if expanded.is_file() else plan
    public = Public.for_home(cohort, index)
    data = Timeline.load(public)
    trace = read_trace(cohort.path / "loops" / folder, key)
    base = cohort.path / "extracts" / key / plan / signature(days)[:10]
    names = {
        "baseline_readings": packets(data, days),
        "baseline_events": raw_events(public, days),
        "baseline_at_decision": as_of(data, trace, days),
        "simulated_response": responses(trace, days),
        "service_decisions": decisions(trace, days),
        "proposal_evidence": evidence(trace, days),
    }
    counts = {k: write_table(base / (k + ".csv"), rows) for k, rows in names.items()}
    table_csv(
        base / "schema.csv",
        [
            {"channel": k, "unit": v.unit, "period_minutes": v.every * STEP_MIN, "source": v.source}
            for k, v in sorted(data.schema.items())
        ],
    )
    save(
        base / "selection.json",
        {
            "cohort": cohort.name,
            "household": key,
            "plan": plan,
            "days": days,
            "channels": len(data.schema),
            "rows": counts,
            "simulation_only": True,
        },
    )
    print(base, counts, flush=True)
    return base


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cohort", default="year")
    cli.add_argument("--home", default="H0484")
    cli.add_argument("--plan", default="statistics")
    cli.add_argument("--days", type=int, nargs="+", default=[27, 55, 244, 245, 261])
    args = cli.parse_args()
    export(settings(args.cohort), args.home, args.days, args.plan)
