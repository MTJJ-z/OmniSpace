"""Run a fixed set of paired experiments, one atomic result per household."""

import argparse
import time
from dataclasses import asdict

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

import psutil
import pyarrow as pa

from homelearn.batch import process, single_writer
from homelearn.models.weights import V2
from homelearn.prepare import path_at
from homelearn.runtime import environment, read, save, signature, source_signature
from homelearn.storage import intact, inventory, parquet, settings
from homelearn.studies.evaluate import fit
from homelearn.studies.windows import SETS, Design, History

SOURCES = (
    "models",
    "features/catalog.py",
    "contracts.py",
    "studies/evaluate.py",
    "studies/windows.py",
    "studies/runner.py",
    "runtime.py",
)


def results_at(cohort, design):
    return cohort.path / "studies" / design.name


def one(job):
    cohort, index, design, uid = job
    key = cohort.key(index)
    base = results_at(cohort, design)
    path = base / "forecasts" / (key + ".parquet")
    marker = base / "manifests" / (key + ".json")
    if marker.is_file():
        prev = read(marker)
        if prev["id"] == uid and intact(base, prev["files"]):
            return prev, True
    if not intact(cohort.path, read(path_at(cohort, index).with_suffix(".json"))["files"]):
        raise ValueError(f"examples changed: {key}")
    panel = History.load(path_at(cohort, index))
    rows = []
    matrices = {f: panel.matrix(SETS[f]) for f in design.inputs}
    for window in panel.windows(design):
        for features, matrix in matrices.items():
            for model in design.predictors:
                rows.append({"home": key, **fit(panel, window, model, features, matrix)})
    if rows:
        table = pa.Table.from_pylist(rows)
    else:
        table = pa.table({"home": pa.array([], pa.string())})
    parquet(path, table)
    rec = {
        "id": uid,
        "home": key,
        "rows": len(rows),
        "calls": sum(not r["fallback"] and r["model"] == "tabpfn" for r in rows),
        "peak_rss": getattr(psutil.Process().memory_info(), "peak_wset", None),
        "warnings": sum(bool(r["warning"]) for r in rows),
        "files": inventory(base, [path]),
    }
    save(marker, rec)
    return rec, False


def experiment(cohort, design, workers=2):
    if cohort.partition == "blind":
        from homelearn.freeze import check_seal

        check_seal(cohort)
    base = results_at(cohort, design)
    examples = read(cohort.path / "examples.json")
    if examples["config"] != cohort.info():
        raise ValueError("configuration mismatch")
    eligible = design.indices(cohort)
    checkpoints = {k: v.sha256 for k, v in V2.items()} if "tabpfn" in design.predictors else {}
    source = source_signature(*SOURCES)
    definition = {
        "experiment": asdict(design),
        "source": source,
        "examples": examples["content"],
        "cohort": cohort.info(),
        "weights": checkpoints,
        "panel": [cohort.key(i) for i in eligible],
    }
    uid = signature(definition)
    with single_writer(base):
        identity = base / "definition.json"
        if identity.exists() and read(identity) != definition:
            raise RuntimeError(f"{base} is a different study. Give your new design a different name.")
        save(identity, definition)
        records = []
        skipped = 0
        then = time.monotonic()
        print(cohort.name, design.name, "panel", len(eligible), uid[:12], flush=True)
        for rec, reused in process(one, ((cohort, i, design, uid) for i in eligible), workers):
            records.append(rec)
            skipped += reused
        elapsed = time.monotonic() - then
        if source != source_signature(*SOURCES) or len(records) != len(eligible):
            raise RuntimeError("protocol changed during evaluation")
        summary = {
            "id": uid,
            "forecasts": signature([r["files"] for r in records]),
            "environment": environment(),
            "peak_worker_bytes": max((r["peak_rss"] or 0) for r in records),
            **{k: sum(r[k] for r in records) for k in ("rows", "calls", "warnings")},
        }
        save(base / "finished.json", summary)
        print(
            design.name,
            summary["rows"],
            "fits",
            summary["calls"],
            "TabPFN calls",
            summary["warnings"],
            "warnings",
            skipped,
            "reused",
            round(elapsed, 1),
            "seconds",
            flush=True,
        )
        return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort")
    parser.add_argument("design", nargs="+")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    for study in args.design:
        experiment(settings(args.cohort), Design.load(study), args.workers)
