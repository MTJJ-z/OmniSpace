"""Additional paired tests. Known modes, missing sensors and purely random nuisance columns."""

import argparse
from collections import defaultdict

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from homelearn.batch import process, single_writer
from homelearn.contracts import Task
from homelearn.features.catalog import CORE
from homelearn.prepare import path_at
from homelearn.runtime import ROOT, environment, read, save, seed_for, signature, source_signature
from homelearn.storage import intact, inventory, parquet, settings
from homelearn.studies.evaluate import fit
from homelearn.studies.runner import SOURCES
from homelearn.studies.summary import interval, table_csv
from homelearn.studies.windows import Design, History, Window

PLAN = ROOT / "configs" / "challenge.json"
AREAS = (*SOURCES, "studies/challenge.py")


def by_mode(data, mode, n, horizon):
    """Mode is known before a setpoint is requested in this diagnostic. Match the exact future dates."""
    ok = np.flatnonzero(np.isfinite(data.data["setpoint"]) & (data.data["mode"] == mode))
    if len(ok) < n + horizon:
        return
    future = ok[n : n + horizon]
    all_modes = np.flatnonzero(np.isfinite(data.data["setpoint"][: ok[n - 1] + 1]))[-n:]
    for tag, train in (("specific", ok[:n]), ("mixed", all_modes)):
        if data.data["start_ready"][train].max() >= data.data["tick"][future[0]]:
            raise ValueError("unsettled labels")
        yield tag, Window(train, future, Task.TEMP)


def corrupt(x, config, seed):
    yield "clean", x
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal((len(x), max(config["nuisance"])))
    mask = rng.random(x.shape)
    for m in config["nuisance"]:
        yield f"noise_{m}", np.column_stack((x, noise[:, :m]))
    for fraction in config["missing"]:
        yield f"missing_{fraction}", np.where(mask < fraction, np.nan, x)


def trials(data, config, rank, seed):
    n, horizon = config["support"], config["horizon"]
    x = data.matrix(CORE)
    if rank < config["mode_homes"]:
        for mode, label in [(0, "cool"), (1, "heat")]:
            for tag, window in by_mode(data, mode, n, horizon):
                yield label, tag, window, x
    if rank < config["stress_homes"]:
        definition = Design("perturbation", 1, ["start", "setpoint"], [n], horizon, ["mean"], ["core"])
        for window in data.windows(definition):
            for tag, matrix in corrupt(x, config, seed):
                yield "stress", tag, window, matrix


def one(job):
    cohort, index, rank, config, uid = job
    key = cohort.key(index)
    base = cohort.path / "studies" / "challenge"
    marker = base / "manifests" / (key + ".json")
    if marker.exists():
        rec = read(marker)
        if rec["id"] == uid and intact(base, rec["files"]):
            return rec
    if not intact(cohort.path, read(path_at(cohort, index).with_suffix(".json"))["files"]):
        raise ValueError(key)
    data = History.load(path_at(cohort, index))
    rows = []
    seen = {}
    for group, tag, window, matrix in trials(data, config, rank, seed_for(cohort.seed, key, "noise")):
        for model in config["models"]:
            ident = (group, window.task, tuple(window.train), model)
            if group != "stress" and ident in seen:
                result = seen[ident]
            else:
                result = fit(data, window, model, tag, matrix)
                seen[ident] = result
            rows.append({**result, "home": key, "group": group, "features": tag})
    path = base / "forecasts" / (key + ".parquet")
    parquet(path, pa.Table.from_pylist(rows) if rows else pa.table({"home": pa.array([], pa.string())}))
    rec = {"id": uid, "rows": len(rows), "files": inventory(base, [path])}
    save(marker, rec)
    return rec


def report(base):
    definition = read(base / "definition.json")
    finished = read(base / "finished.json")
    if signature(definition) != finished["id"]:
        raise ValueError("identity")
    hashes = []
    groups = defaultdict(dict)
    for home in definition["panel"]:
        rec = read(base / "manifests" / (home + ".json"))
        if rec["id"] != finished["id"] or not intact(base, rec["files"]):
            raise ValueError("corrupt panel")
        hashes.append(signature(rec))
        paired = {}
        for row in pq.read_table(
            base / "forecasts" / (home + ".parquet"), use_threads=False
        ).to_pylist():
            key = row["group"], row["task"]
            answer = row["test_days"], row["actual"]
            if paired.setdefault(key, answer) != answer:
                raise ValueError("different test block")
            groups[(*key, row["model"], row["features"])][home] = row
    if signature(hashes) != finished["results"]:
        raise ValueError("missing results")
    table = []
    for (group, task, model, tag), arm in sorted(groups.items()):
        control = "clean" if group == "stress" else "mixed"
        other = groups[(group, task, model, control)]
        if not arm.keys() == other.keys():
            raise ValueError("unpaired homes")
        diff = np.array([v["loss"] - other[k]["loss"] for k, v in arm.items()])
        lo, hi = interval(diff)
        table.append(
            {
                "group": group,
                "task": task,
                "model": model,
                "arm": tag,
                "homes": len(arm),
                "loss": float(np.mean([v["loss"] for v in arm.values()])),
                "accuracy": float(np.mean([v["accuracy"] for v in arm.values()])),
                "different": sum(r["train_days"] != other[k]["train_days"] for k, r in arm.items()),
                "fallbacks": sum(bool(r["fallback"]) for r in arm.values()),
                "delta": float(diff.mean()),
                "lower": lo,
                "upper": hi,
            }
        )
    save(base / "summary.json", {"id": finished["id"], "metrics": table})
    table_csv(base / "metrics.csv", table)


def challenge(cohort, workers):
    if cohort.partition == "blind":
        from homelearn.freeze import check_seal

        check_seal(cohort)
    base = cohort.path / "studies" / "challenge"
    config = read(PLAN)
    design = Design(
        "challenge",
        max(config["mode_homes"], config["stress_homes"]),
        ["start", "setpoint"],
        [config["support"]],
        config["horizon"],
        config["models"],
        ["core"],
    )
    panel = design.indices(cohort)
    definition = {
        "cohort": cohort.info(),
        "data": read(cohort.path / "examples.json")["content"],
        "source": source_signature(*AREAS),
        "config": config,
        "panel": [cohort.key(i) for i in panel],
    }
    uid = signature(definition)
    with single_writer(base):
        identity = base / "definition.json"
        if identity.exists() and read(identity) != definition:
            raise RuntimeError("new protocol needed")
        save(identity, definition)
        jobs = ((cohort, index, rank, config, uid) for rank, index in enumerate(panel))
        hashes = [signature(rec) for rec in process(one, jobs, workers)]
        if source_signature(*AREAS) != definition["source"]:
            raise RuntimeError("study changed")
        save(
            base / "finished.json",
            {"id": uid, "results": signature(hashes), "environment": environment()},
        )
    report(base)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    challenge(settings(args.cohort), args.workers)
