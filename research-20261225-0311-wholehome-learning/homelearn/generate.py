"""Materialize a reproducible whole-home cohort. Example: python -m homelearn.generate smoke."""

import argparse
import time
from collections import Counter
from dataclasses import asdict

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

import pyarrow as pa

from homelearn.batch import process, single_writer
from homelearn.contracts import DAY, STEP_MIN
from homelearn.ingest import acquire
from homelearn.runtime import Cohort, environment, read, save, signature, source_signature
from homelearn.storage import Public, intact, inventory, parquet, settings
from homelearn.world.house import CONNECTIONS
from homelearn.world.simulate import simulate

SOURCES = (
    "world",
    "contracts.py",
    "channels.py",
    "ingest.py",
    "generate.py",
    "storage.py",
    "runtime.py",
)


def generation_id(cohort):
    return signature({"source": source_signature(*SOURCES), "config": cohort.info()})


def one(job):
    cohort, index, uid = job
    base = cohort.path
    key = cohort.key(index)
    marker = base / "generation" / (key + ".json")
    if marker.exists():
        previous = read(marker)
        if previous["id"] == uid and intact(base, previous["files"]):
            return previous, True
    result = simulate(cohort, index)
    actual = [e for response in result.actual for e in response.events]
    data = acquire(result.signals, actual, cohort.seed_at(index), stress=cohort.generator == "alternate")
    visible = Public.for_home(cohort, index).path
    hidden = base / "sealed" / key
    if not all(name.rsplit(".", 1)[0] in result.profile.home.devices for name in data.channels):
        raise ValueError("channel outside household graph")
    if data.samples.num_rows != cohort.days * DAY or data.samples.num_columns != len(data.channels) + 2:
        raise ValueError("incomplete acquisition")
    save(
        visible / "home.json",
        {
            "home": asdict(result.profile.home),
            "adjacency": CONNECTIONS,
            "step_minutes": STEP_MIN,
            "channels": {name: asdict(ch) for name, ch in data.channels.items()},
        },
    )
    parquet(visible / "signals.parquet", data.samples)
    parquet(visible / "events.parquet", data.actions)
    # These are the only inputs to a counterfactual rollout and never join the task tables.
    save(hidden / "profile.json", {"profile": asdict(result.profile), "injections": data.quality})
    days = []
    for e, row, response in zip(result.evenings, result.free, result.actual, strict=True):
        fields = asdict(e)
        fields.update(
            mode=e.wish.mode.value,
            target=e.wish.target,
            free=row.tolist(),
            natural_kwh=response.kwh,
            natural_reach=response.reached,
        )
        del fields["wish"]
        days.append(fields)
    parquet(hidden / "outcomes.parquet", pa.Table.from_pylist(days))
    files = inventory(
        base,
        [
            visible / "home.json",
            visible / "signals.parquet",
            visible / "events.parquet",
            hidden / "profile.json",
            hidden / "outcomes.parquet",
        ],
    )
    counts = {
        "frames": data.samples.num_rows,
        "events": data.actions.num_rows,
        "scheduled": data.quality["scheduled"],
        "lost": data.quality["lost"],
        "delayed": data.quality["delayed_ticks"],
        "offline": data.quality["offline_ticks"],
        "bytes": sum(f["bytes"] for f in files.values()),
    }
    rec = {"id": uid, "key": key, "files": files, "counts": counts, "channels": list(data.channels)}
    save(marker, rec)
    return rec, False


def generate(cohort: Cohort, workers=1):
    if cohort.partition == "blind":
        from homelearn.freeze import check_seal

        check_seal(cohort)
    uid = generation_id(cohort)
    base = cohort.path
    with single_writer(base / "generation"):
        identity = base / "generation" / "identity.json"
        if identity.exists() and read(identity)["id"] != uid:
            raise RuntimeError(
                f"Changed simulator or configuration. Use a new cohort name, {cohort.name} already exists."
            )
        save(identity, {"id": uid, "config": cohort.info(), "environment": environment()})
        then = time.monotonic()
        totals = Counter()
        all_channels = set()
        reused = 0
        parts = []
        jobs = ((cohort, i, uid) for i in range(cohort.homes))
        for rec, skip in process(one, jobs, workers):
            totals.update(rec["counts"])
            all_channels.update(rec["channels"])
            parts.append(signature(rec["files"]))
            reused += skip
        if generation_id(cohort) != uid:
            raise RuntimeError("generator modified during run")
        summary = {
            "id": uid,
            "config": cohort.info(),
            "content": signature(parts),
            "totals": dict(totals),
            "channels": sorted(all_channels),
            "environment": environment(),
        }
        save(base / "dataset.json", summary)
        print(
            cohort.name,
            dict(totals),
            len(all_channels),
            "channels",
            reused,
            "reused",
            round(time.monotonic() - then, 2),
            "seconds",
            flush=True,
        )
        return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", nargs="+")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    for name in args.cohort:
        generate(settings(name), args.workers)
