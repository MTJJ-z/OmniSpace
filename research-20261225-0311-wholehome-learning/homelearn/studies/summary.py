"""Evidence at household grain. CIs resample paired homes, never individual ticks or repeated test days."""

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import pyarrow.parquet as pq

from homelearn.contracts import Kind, Task
from homelearn.runtime import read, save, seed_for, signature, writing
from homelearn.storage import intact, settings
from homelearn.studies.runner import results_at
from homelearn.studies.windows import Design


def interval(difference, seed=3127, repeats=2000):
    x = np.asarray(difference, dtype=float)
    if x.ndim != 1 or not len(x) or not np.isfinite(x).all():
        raise ValueError("expected a finite vector of paired differences")
    if len(x) == 1:
        return [None, None]
    if np.ptp(x) < 1.0e-13:
        return [float(x[0]), float(x[0])]
    rng = np.random.default_rng(seed)
    values = []
    for i in range(0, repeats, 100):
        mask = rng.integers(0, len(x), (min(100, repeats - i), len(x)))
        values.append(x[mask].mean(axis=1))
    return np.quantile(np.concatenate(values), [0.025, 0.975]).tolist()


def ratio(v, d):
    return float(v / d) if d else None


def reliability(y, p):
    y, p = np.asarray(y).ravel(), np.asarray(p).ravel()
    predicted = p >= 0.5
    positive = y == 1
    tp = np.sum(predicted & positive)
    tn = np.sum(~predicted & ~positive)
    rec = ratio(tp, positive.sum())
    spec = ratio(tn, (~positive).sum())
    bins = np.minimum(9, np.floor(p * 10).astype(int))
    count = np.bincount(bins, minlength=10)
    total = np.bincount(bins, weights=p, minlength=10)
    observed = np.bincount(bins, weights=y, minlength=10)
    return {
        "prevalence": float(y.mean()),
        "precision": ratio(tp, predicted.sum()),
        "recall": rec,
        "specificity": spec,
        "balanced": (rec + spec) / 2 if rec is not None and spec is not None else None,
        "brier": float(np.mean((p - y) ** 2)),
        "ece": float(np.abs(total - observed).sum() / len(p)),
        "reliability": [
            [int(n), ratio(v, n), ratio(k, n)] for n, v, k in zip(count, total, observed, strict=True)
        ],
    }


@dataclass(slots=True)
class Row:
    home: str
    loss: float
    accuracy: float
    fallback: str
    latency: float
    active: int
    variable: bool
    actual: np.ndarray
    prediction: np.ndarray
    end: int


def forecasts(base, definition, finished):
    hashes = []
    count = 0
    design = definition["experiment"]
    for key in definition["panel"]:
        part = read(base / "manifests" / (key + ".json"))
        if part["id"] != finished["id"] or not intact(base, part["files"]):
            raise ValueError(f"forecast integrity failed: {key}")
        hashes.append(part["files"])
        if not part["rows"]:
            continue
        rows = pq.read_table(base / "forecasts" / (key + ".parquet"), use_threads=False).to_pylist()
        count += len(rows)
        checked = defaultdict(set)
        pair = {}
        for r in rows:
            w = r["task"], r["n"]
            dates = r["train_days"] + r["test_days"]
            if (
                len(r["train_days"]) != r["n"]
                or len(r["test_days"]) != design["horizon"]
                or r["home"] != key
                or dates != sorted(set(dates))
            ):
                raise ValueError(f"invalid temporal window: {key}")
            truth = dates, r["actual"]
            if pair.setdefault(w, truth) != truth:
                raise ValueError("unpaired dates or outcomes")
            checked[w].add((r["features"], r["model"]))
            yield (
                (r["task"], r["n"], r["features"], r["model"]),
                Row(
                    key,
                    r["loss"],
                    r["accuracy"],
                    r["fallback"],
                    r["latency_ms"],
                    r["active_features"],
                    r["train_unique"] > 1,
                    np.asarray(r["actual"]),
                    np.asarray(r["prediction"]),
                    r["train_days"][-1] + 1,
                ),
            )
        size = len(design["predictors"]) * len(design["inputs"])
        if any(len(v) != size for v in checked.values()) or len(checked) * size != len(rows):
            raise ValueError("missing or extra method within paired comparison")
    if finished["rows"] != count or finished["forecasts"] != signature(hashes):
        raise ValueError("incomplete study")


def aggregate(key, group, total):
    task, n, features, model = key
    y = np.array([r.actual for r in group])
    p = np.array([r.prediction for r in group])
    use = np.array([not r.fallback for r in group])
    latency = np.array([r.latency for r in group])[use]
    losses = np.array([r.loss for r in group])
    result = {
        "task": task,
        "n": n,
        "features": features,
        "model": model,
        "homes": len(group),
        "total": total,
        "predictions": int(y.size),
        "fitted": int(use.sum()),
        "constant": sum(not r.variable for r in group),
        "loss": float(np.mean(losses)),
        "accuracy": float(np.mean([r.accuracy for r in group])),
        "bias": float((p - y).mean()),
        "rmse": float(np.sqrt(np.mean((y - p) ** 2))),
        "median_days": float(np.median([r.end for r in group])),
        "median_ms": float(np.median(latency)) if len(latency) else None,
        "p95_ms": float(np.quantile(latency, 0.95)) if len(latency) else None,
        "mean_active": float(np.mean([r.active for r in group])),
        "fit_loss": float(losses[use].mean()) if use.any() else None,
    }
    if Task(task).kind == Kind.CLF:
        result.update(reliability(y, p))
    elif task == "setpoint":
        stepped = np.floor(p + 0.5)
        result["exact_degree"] = float(np.mean(stepped == y))
        result["rounded_mae"] = float(np.mean(np.abs(stepped - y)))
        result["rounded_within_one"] = float(np.mean(np.abs(stepped - y) <= 1))
    return result


def paired(control, proposal, seed, *, eligible=False):
    if [r.home for r in control] != [r.home for r in proposal]:
        raise ValueError("not the same households in the same order")
    selection = [
        (a, b)
        for a, b in zip(control, proposal, strict=True)
        if not eligible or (not a.fallback and not b.fallback)
    ]
    if not selection:
        return None
    old = np.array([a.loss for a, _ in selection])
    new = np.array([b.loss for _, b in selection])
    delta = new - old
    return {
        "homes": len(delta),
        "delta": float(delta.mean()),
        "control_loss": float(old.mean()),
        "proposal_loss": float(new.mean()),
        "ci": interval(delta, seed),
        "win": float(np.mean(delta < -1.0e-6)),
        "tie": float(np.mean(np.abs(delta) <= 1.0e-6)),
    }


def table_csv(path, results):
    names = list(dict.fromkeys(k for r in results for k in r if k != "reliability"))
    with writing(path) as tmp, tmp.open("w", newline="", encoding="utf-8-sig") as fd:
        writer = csv.DictWriter(fd, fieldnames=names, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)


def summarize(base):
    definition = read(base / "definition.json")
    finished = read(base / "finished.json")
    if finished["id"] != signature(definition):
        raise ValueError("mismatched study identity")
    groups = defaultdict(list)
    for key, row in forecasts(base, definition, finished):
        groups[key].append(row)
    if not groups:
        raise ValueError("no evaluable observations")
    metrics = []
    comparisons = []
    for key, group in sorted(groups.items()):
        task, n, features, model = key
        metrics.append(aggregate(key, group, len(definition["panel"])))
        if model != "tabpfn":
            continue
        for competitor in ("mean", "median", "decay", "linear", "forest", "last", "mode"):
            other = (task, n, features, competitor)
            if other not in groups:
                continue
            seed = seed_for("paired", task, n)
            comparisons.append(
                {
                    "task": task,
                    "n": n,
                    "features": features,
                    "control": competitor,
                    "proposal": model,
                    "all": paired(groups[other], group, seed),
                    "active": paired(groups[other], group, seed, eligible=True),
                }
            )
    data = {"id": finished["id"], "metrics": metrics, "pairs": comparisons}
    save(base / "summary.json", data)
    table_csv(base / "metrics.csv", metrics)
    print(base.name, len(metrics), "cells", len(comparisons), "paired contrasts", flush=True)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort")
    parser.add_argument("design", nargs="+")
    args = parser.parse_args()
    for name in args.design:
        summarize(results_at(settings(args.cohort), Design.load(name)))
