"""Public-only task materialization. No imports from the synthetic world or sealed records."""

import argparse
from collections import Counter

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

import numpy as np
import pyarrow as pa

from homelearn.batch import process, single_writer
from homelearn.contracts import AC
from homelearn.features.catalog import INPUTS, calculate
from homelearn.labels import SUPERVISED, WATCH, observed, triggers
from homelearn.observations import Timeline
from homelearn.runtime import environment, read, save, signature, source_signature
from homelearn.storage import Public, intact, inventory, parquet, settings

SOURCES = ("features/catalog.py", "observations.py", "labels.py", "prepare.py", "contracts.py")


def build(public: Public):
    data = Timeline.load(public, INPUTS | WATCH)
    op = triggers(data)
    decisions = data.snapshot(op.ticks.clip(0))
    features = calculate(decisions)
    output = observed(data, public.activity(AC), op)
    for k, values in features.items():
        output[k] = pa.array(np.where(op.eligible, values, np.nan), type=pa.float32(), from_pandas=True)
    for task in SUPERVISED:
        output[task.value] = pa.array(output[task], type=pa.float32(), from_pandas=True)
    return pa.table(
        {"day": np.arange(data.days, dtype="i4"), "tick": op.ticks, "eligibility": op.reason, **output}
    )


def path_at(cohort, index):
    return cohort.path / "examples" / (cohort.key(index) + ".parquet")


def one(job):
    cohort, index, uid = job
    path = path_at(cohort, index)
    marker = path.with_suffix(".json")
    if marker.exists():
        rec = read(marker)
        if rec["id"] == uid and intact(cohort.path, rec["files"]):
            return rec, True
    partition = read(cohort.path / "generation" / (cohort.key(index) + ".json"))
    if not intact(cohort.path, {k: v for k, v in partition["files"].items() if k.startswith("public/")}):
        raise RuntimeError(f"damaged public partition {index}")
    table = build(Public.for_home(cohort, index))
    parquet(path, table)
    counts = {
        k: dict(Counter(table[k].to_pylist())) for k in ("label_status", "reach_state", "eligibility")
    }
    counts["tasks"] = {task.value: table.num_rows - table[task].null_count for task in SUPERVISED}
    rec = {"id": uid, "files": inventory(cohort.path, [path]), "counts": counts}
    save(marker, rec)
    return rec, False


def prepare(cohort, workers=2):
    if cohort.partition == "blind":
        from homelearn.freeze import check_seal

        check_seal(cohort)
    dataset = read(cohort.path / "dataset.json")
    if dataset["config"] != cohort.info():
        raise RuntimeError("wrong cohort")
    uid = signature((source_signature(*SOURCES), dataset["content"]))
    with single_writer(cohort.path / "examples"):
        totals = {}
        reused = 0
        hashes = []
        for rec, skip in process(one, ((cohort, i, uid) for i in range(cohort.homes)), workers):
            for k, v in rec["counts"].items():
                totals.setdefault(k, Counter()).update(v)
            hashes.append(signature(rec["files"]))
            reused += skip
        summary = {
            "id": uid,
            "config": cohort.info(),
            "dataset": dataset["content"],
            "content": signature(hashes),
            "counts": totals,
            "environment": environment(),
        }
        save(cohort.path / "examples.json", summary)
        print(cohort.name, reused, "reused", totals["tasks"], totals["eligibility"], flush=True)
        return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", nargs="+")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    for name in args.cohort:
        prepare(settings(name), args.workers)
