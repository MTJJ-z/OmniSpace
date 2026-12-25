"""One household at a time, recoverable, content-addressed generation with separated outputs."""

import argparse

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from homelearn.runtime import digest, environment, read, save, signature, writing
from realism.datasets import fingerprints

from . import ROOT, RUNS
from .building import solve
from .chains import activity_metrics
from .cohort import cases
from .contract import publish, verify_public
from .devices import appliances
from .layout import DAY, Case
from .life import check_life, lives
from .panel import analyse, minute_panel, prior_panel
from .sensors import observe

MODULES = (
    "__init__",
    "building",
    "cohort",
    "comfort",
    "contract",
    "devices",
    "layout",
    "life",
    "sensors",
)
STATS = ("panel", "chains", "run")
LOCK = ROOT / "evidence" / "freeze.json"
PRIVATE = RUNS / "private"
PUBLIC = RUNS / "public"


def files(names):
    return {name: signature((ROOT / "familytrace" / (name + ".py")).read_text("utf8")) for name in names}


def identity():
    return dict(
        protocol=signature(read(ROOT / "protocol.json")),
        generator=files(MODULES),
        baseline=fingerprints(),
        diagnostics=files(STATS),
    )


def freeze():
    here = identity()
    if LOCK.exists():
        if here != read(LOCK):
            raise RuntimeError("Frozen inputs changed. Create an independent run.")
    else:
        save(LOCK, here)
    print("fingerprint", signature(here))


def location(case):
    return PRIVATE / case.group / case.key, PUBLIC / case.group / case.key


def run_one(case: Case, batch: str):
    private, public = location(case)
    if (private / "result.json").is_file():
        existing = read(private / "result.json")
        if existing["identity"] != batch:
            raise ValueError(f"Different result already present for {case.key}")
        if (
            all(
                (public / k).is_file() and digest(public / k) == h for k, h in existing["packets"].items()
            )
            and digest(private / "days.parquet") == existing["days"]
        ):
            return existing
        raise ValueError(f"Damaged records for {case.key}")
    life = lives(case)
    check_life(life)
    measurements = []
    summary = {}
    if case.group == "paired":
        old = prior_panel(case)
        if old.members != life.members or not np.allclose(
            old.outside, life.calendar["temp"], atol=1e-4, rtol=1e-6
        ):
            raise ValueError("unpaired household or weather")
        old_row, old_hours, _ = analyse(old)
        summary["prior"] = old_row
        measurements.extend([dict(version="prior", **z) for z in old_hours])
        del old
    b = solve(appliances(life))
    panel = minute_panel(b)
    new_row, new_hours, daily = analyse(panel)
    obs = observe(b)
    summary["new"] = new_row | activity_metrics(panel, b, obs)
    measurements.extend([dict(version="new", **z) for z in new_hours])
    with writing(private / "days.parquet") as tmp:
        pq.write_table(pa.table(daily), tmp)
    hashes = publish(public, obs)
    result = dict(
        home=case.key,
        identity=batch,
        summaries=summary,
        hourly=measurements,
        devices=obs.diagnostics,
        packets=hashes,
        days=digest(private / "days.parquet"),
    )
    save(private / "result.json", result)
    return result


def verify_one(case: Case, batch: str):
    private, public = location(case)
    row = read(private / "result.json")
    if (
        row["home"] != case.key
        or row["identity"] != batch
        or row["days"] != digest(private / "days.parquet")
    ):
        raise ValueError(case.key)
    n = verify_public(public, case.days * DAY * 60, row["packets"])
    if n != sum(d["received"] for d in row["devices"]) or n != row["summaries"]["new"]["packets"]:
        raise ValueError("delivery accounting")
    return row


def main(group, verify=False):
    ident = identity()
    if group != "development" and (not LOCK.exists() or read(LOCK) != ident):
        raise RuntimeError("Freeze the reviewed source files first")
    batch = signature(ident)
    panel = cases(group)
    seen = {}
    rows = 0
    for number, case in enumerate(panel, 1):
        result = verify_one(case, batch) if verify else run_one(case, batch)
        rows += result["summaries"]["new"]["packets"]
        seen[case.key] = digest(location(case)[0] / "result.json")
        if number % 10 == 0 or number == 1 or number == len(panel):
            print(group, number, len(panel), case.key, rows, "packets", flush=True)
    if ident != identity():
        raise RuntimeError("Sources changed while running")
    target = PRIVATE / group / "complete.json"
    if verify:
        manifest = read(target)
        if seen != manifest["households"] or rows != manifest["packets"]:
            raise ValueError("manifest")
    else:
        save(target, dict(identity=batch, environment=environment(), packets=rows, households=seen))
    print("verified" if verify else "complete", group, signature(seen))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=["freeze", "development", "paired", "replication"])
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.group == "freeze":
        freeze()
    else:
        main(args.group, args.verify)
