"""Diagnostic: replay a fixed subset one query at a time to detect dependence on later inputs."""

import numpy as np
import pyarrow.parquet as pq

from homelearn.batch import process
from homelearn.contracts import Task
from homelearn.features.catalog import CORE
from homelearn.runtime import save
from homelearn.studies.evaluate import fit
from homelearn.studies.windows import History, Window


def single(job):
    cohort, key = job
    base = cohort.path / "studies" / "replicate"
    forecasts = pq.read_table(base / "forecasts" / (key + ".parquet"), use_threads=False).to_pylist()
    history = History.load(cohort.path / "examples" / (key + ".parquet"))
    matrix = history.matrix(CORE)
    rows = []
    for item in forecasts:
        if item["model"] != "tabpfn":
            continue
        task = Task(item["task"])
        results = []
        for day in item["test_days"]:
            w = Window(np.asarray(item["train_days"]), np.array([day]), task)
            r = fit(history, w, "tabpfn", "core", matrix)
            results.append(r["prediction"][0])
        diff = np.abs(np.asarray(results) - np.asarray(item["prediction"]))
        single_loss = (
            float(np.mean((np.asarray(results) - item["actual"]) ** 2))
            if task == Task.START
            else float(np.mean(np.abs(np.asarray(results) - item["actual"])))
        )
        rows.append(
            {
                "home": key,
                "task": item["task"],
                "fallback": item["fallback"],
                "max_abs": float(diff.max()),
                "n": len(results),
                "over_1e-4": int((diff > 1e-4).sum()),
                "loss_change": single_loss - item["loss"],
            }
        )
    return rows


def recheck(cohort, design, size, workers):
    jobs = [(cohort, cohort.key(i)) for i in design.indices(cohort)[:size]]
    rows = [row for result in process(single, jobs, workers) for row in result]
    stats = {}
    for task in ("setpoint", "start"):
        tests = [r for r in rows if r["task"] == task]
        stats[task] = {
            "homes": len(tests),
            "queries": sum(r["n"] for r in tests),
            "real_calls": sum(r["n"] for r in tests if not r["fallback"]),
            "max_abs": max(r["max_abs"] for r in tests),
            "over_1e-4": sum(r["over_1e-4"] for r in tests),
            "loss_change": float(np.mean([r["loss_change"] for r in tests])),
        }
    save(cohort.path / "exploratory" / "per_query.json", {"summary": stats, "rows": rows})
    print("per query", stats, flush=True)
