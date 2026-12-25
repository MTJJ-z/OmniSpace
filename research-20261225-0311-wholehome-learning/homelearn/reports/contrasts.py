"""Pre-specified comparisons of paired forecasts. Hidden traits may stratify results after fitting."""

import argparse
from collections import defaultdict

import numpy as np
import pyarrow.parquet as pq

from homelearn.contracts import Kind, Task
from homelearn.runtime import read, save, seed_for
from homelearn.storage import settings
from homelearn.studies.summary import interval, table_csv


def contrast(a, b, metric, seed):
    if not a or not a.keys() == b.keys():
        raise ValueError("missing pairs")
    keys = list(a)
    av = np.array([a[k][metric] for k in keys])
    bv = np.array([b[k][metric] for k in keys])
    d = bv - av
    lower, upper = interval(d, seed)
    return {
        "homes": len(d),
        "metric": metric,
        "control_mean": float(av.mean()),
        "test_mean": float(bv.mean()),
        "delta": float(d.mean()),
        "lower": lower,
        "upper": upper,
        "test_better": float(np.mean(d < -1.0e-6 if metric in ("loss", "rounded_mae") else d > 1.0e-6)),
    }


def project(row):
    p = np.array(row["prediction"])
    y = np.array(row["actual"])
    result = {"loss": row["loss"], "accuracy": row["accuracy"], "warn": bool(row["warning"])}
    if row["task"] == "setpoint":
        rounded = np.floor(p + 0.5)
        result.update(
            rounded_mae=float(np.mean(np.abs(rounded - y))),
            within_one=float(np.mean(np.abs(rounded - y) <= 1)),
            exact=float(np.mean(rounded == y)),
        )
    return result


def explain(cohort):
    main = cohort.path / "studies" / "main"
    definition = read(main / "definition.json")
    if read(main / "finished.json")["id"] != read(main / "summary.json")["id"]:
        raise ValueError("run the paired summary first")
    data = defaultdict(lambda: defaultdict(dict))
    warnings = []
    for home in definition["panel"]:
        profile = read(cohort.path / "sealed" / home / "profile.json")["profile"]
        rows = pq.read_table(main / "forecasts" / (home + ".parquet"), use_threads=False).to_pylist()
        issues = {r["task"] for r in rows if r["warning"]}
        for r in rows:
            task = r["task"]
            if r["warning"]:
                warnings.append({k: r[k] for k in ["home", "model", "task", "warning"]})
            if r["model"] not in ("mean", "median", "forest", "tabpfn", "linear", "decay"):
                continue
            checks = ["all", "constant" if r["train_unique"] == 1 else "varied"]
            if task not in issues:
                checks.append("without_warning")
            if task in ("start", "setpoint"):
                checks.append("climate_" + profile["climate"])
                if cohort.generator == "standard":
                    checks.append("behavior_" + profile["trait"])
                    checks.append("noise_" + str(profile["noise"]))
                checks.append("short" if r["train_days"][-1] < 30 else "long")
            item = project(r)
            for check in checks:
                data[(task, check)][r["model"]][home] = item
    rows = []
    for (task, subgroup), arms in sorted(data.items()):
        stat = "mean" if Task(task).kind == Kind.CLF else "median"
        metrics = ["loss", "accuracy"]
        if task == "setpoint":
            metrics += ["rounded_mae", "within_one", "exact"]
        pairs = [(stat, "tabpfn"), ("forest", "tabpfn")]
        if subgroup == "all":
            pairs.extend([("linear", "tabpfn"), ("decay", "tabpfn"), (stat, "forest")])
        for control, model in pairs:
            for metric in metrics if subgroup == "all" else metrics[:2]:
                diff = contrast(
                    arms[control],
                    arms[model],
                    metric,
                    seed_for("paired", task, definition["experiment"]["sizes"][0]),
                )
                rows.append(
                    {"task": task, "group": subgroup, "baseline": control, "model": model, **diff}
                )
    save(main / "contrasts.json", {"contrasts": rows, "warnings": warnings})
    table_csv(main / "contrasts.csv", rows)
    print(cohort.name, len(rows), "contrasts", len(warnings), "warning rows", flush=True)


def compare_features(cohort):
    base = cohort.path / "studies" / "features"
    definition = read(base / "definition.json")
    if read(base / "finished.json")["id"] != read(base / "summary.json")["id"]:
        raise ValueError("mismatched summaries")
    groups = defaultdict(lambda: defaultdict(dict))
    for home in definition["panel"]:
        for r in pq.read_table(base / "forecasts" / (home + ".parquet"), use_threads=False).to_pylist():
            groups[(r["task"], r["model"])][r["features"]][home] = project(r)
    contrasts = []
    for (task, model), arms in sorted(groups.items()):
        pairs = [("core", k) for k in arms if k != "core"]
        pairs.extend(
            [
                ("select", "create"),
                ("select", "novel"),
                ("create", "checked"),
                ("novel", "checked_novel"),
            ]
        )
        for a, b in pairs:
            contrasts.append(
                {
                    "task": task,
                    "model": model,
                    "baseline": a,
                    "alternative": b,
                    **contrast(arms[a], arms[b], "loss", seed_for("feature", task, model)),
                }
            )
    save(base / "contrasts.json", {"contrasts": contrasts})
    table_csv(base / "contrasts.csv", contrasts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort")
    args = parser.parse_args()
    explain(settings(args.cohort))
    compare_features(settings(args.cohort))
