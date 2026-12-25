"""Replay every home with a second clock audit. Keep exploratory diagnostics outside the frozen run."""

import argparse
from collections import defaultdict

import numpy as np
import pandas as pd
from homelearn.runtime import digest, read, save, signature

from . import RUNS
from .building import MODE, solve
from .cohort import cases
from .concurrent import concurrent, samples
from .devices import appliances
from .diary import person_days, transitions
from .life import check_life, lives
from .report import EVIDENCE, GROUPS, checksum, csv
from .run import LOCK, PRIVATE, files, identity, location
from .visibility import inspect

MODULES = ("visibility", "concurrent", "diary", "replay")
CACHE = RUNS / "diagnostics" / "episodes"


def check_version():
    if read(LOCK) != identity():
        raise RuntimeError("inputs changed")
    return signature(dict(frozen=identity(), audit=files(MODULES)))


def one(c, tag, expected):
    path = CACHE / c.group / (c.key + ".json")
    if path.exists():
        data = read(path)
        if data["tag"] == tag and data["parent"] == expected and data["home"] == c.key:
            if signature(data["payload"]) != data["checksum"]:
                raise RuntimeError("broken replay")
            return data["payload"]
    folder, public = location(c)
    if digest(folder / "result.json") != expected:
        raise ValueError("source mismatch")
    sealed = read(folder / "result.json")
    if any(digest(public / name) != v for name, v in sealed["packets"].items()):
        raise ValueError("observation mismatch")
    row = sealed["summaries"]["new"]
    life = lives(c)
    check_life(life)
    d = appliances(life)
    grid, reason, captures, determinants = inspect(d, row)
    summary, delays = transitions(d)
    b = solve(d)
    if row["ac_hours"] != (b.op(MODE) > 0).sum() / 60 or row["shower_cycles"] != len(
        delays["shower_duration"]
    ):
        raise ValueError("different trajectories")
    moments = concurrent(b)
    available = {r["name"] for r in read(public / "channels.json")}
    choices = samples(b, *determinants, available)
    for key in ("both", "both_and_light"):
        if moments[key]["first"] > 44:
            choices[key] = moments[key]["first"]
    payload = dict(
        grid=grid,
        reason=reason,
        counts=captures | summary,
        person=person_days(life),
        delays={k: v.tolist() for k, v in delays.items()},
        overlap=moments,
        choices=choices,
    )
    save(path, dict(home=c.key, parent=expected, tag=tag, payload=payload, checksum=signature(payload)))
    return payload


def fold(group, records):
    rows = {}
    for key, by in (("grid", ["step", "phase"]), ("person", ["scope"])):
        data = pd.DataFrame([entry for d in records for entry in d[key]])
        rows[key] = data.groupby(by, sort=True, as_index=False).sum()
    for key in ("counts", "reason"):
        rows[key] = pd.DataFrame([d[key] for d in records]).sum().to_frame().T
    waits = []
    for name in records[0]["delays"]:
        data = np.concatenate([x["delays"][name] for x in records])
        if not len(data):
            waits.append(dict(interval=name, n=0))
            continue
        p10, p50, p90 = np.quantile(data, [0.1, 0.5, 0.9])
        waits.append(
            dict(
                interval=name,
                n=len(data),
                p10=p10,
                median=p50,
                p90=p90,
                mean=data.mean(),
                minimum=data.min(),
                maximum=data.max(),
            )
        )
    rows["delays"] = pd.DataFrame(waits)
    events = []
    for key in records[0]["overlap"]:
        x = pd.DataFrame([d["overlap"][key] for d in records])
        events.append(
            dict(event=key, homes=int(x.days.gt(0).sum()), days=x.days.sum(), minutes=x.minutes.sum())
        )
    rows["overlap"] = pd.DataFrame(events)
    for table in rows.values():
        table.insert(0, "panel", group)
    return rows


def replay():
    tag = check_version()
    choices = {}
    summaries = defaultdict(list)
    parents = {}
    for group in GROUPS:
        m = read(PRIVATE / group / "complete.json")
        if m["identity"] != signature(identity()):
            raise ValueError("simulation manifest")
        parents[group] = signature(m["households"])
        records = []
        for i, c in enumerate(cases(group), 1):
            data = one(c, tag, m["households"][c.key])
            records.append(data)
            if group == "paired":
                for key, t in data["choices"].items():
                    choices.setdefault(key, dict(home=c.key, minute=t))
            if i % 20 == 0 or i == 1 or i == len(cases(group)):
                print(group, i, c.key, "candidate scenes", len(choices), flush=True)
        for key, x in fold(group, records).items():
            summaries[key].append(x)
    if check_version() != tag:
        raise RuntimeError("audit source changed while running")
    tables = {}
    for key, parts in summaries.items():
        path = EVIDENCE / ("event_" + key + ".csv")
        csv(path, pd.concat(parts, ignore_index=True))
        tables[path.name] = checksum(path)
    save(EVIDENCE / "events.json", dict(audit=tag, parents=parents, anchors=choices, tables=tables))
    verify()


def verify():
    event = read(EVIDENCE / "events.json")
    source = read(EVIDENCE / "manifest.json")
    if event["audit"] != check_version() or any(
        event["parents"][g] != source["groups"][g]["result_set"] for g in GROUPS
    ):
        raise ValueError("replay freeze")
    if any(checksum(EVIDENCE / k) != v for k, v in event["tables"].items()):
        raise ValueError("event digest")
    count = pd.read_csv(EVIDENCE / "counts.csv").set_index(["panel", "metric"])
    for group in GROUPS:

        def panel(key, group=group):
            data = pd.read_csv(EVIDENCE / ("event_" + key + ".csv"))
            return data[data.panel == group].drop(columns="panel")

        reason = panel("reason").iloc[0]
        row = panel("counts").iloc[0]
        if not (
            reason.sum() == row.signal == count.loc[(group, "matched_all"), "denominator"]
            and reason.matched == count.loc[(group, "matched_all"), "numerator"]
            and row.no_delta + row.incoming + row.outgoing == row.doors
        ):
            raise ValueError("event counts")
        grid = panel("grid")
        for step, d in grid.groupby("step"):
            if len(d) != step or d.sampled.sum() != row.rings or d.sampled_chains.sum() != row.signal:
                raise ValueError("polling phases")
    print("verified", event["parents"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    verify() if cli.parse_args().verify else replay()
