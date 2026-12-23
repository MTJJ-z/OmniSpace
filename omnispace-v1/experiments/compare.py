"""Summarize development runs, choose on predeclared state loss and compare paired errors."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from omni.graph import VARIANTS
from omni.series import TASKS

from .baselines import BASELINES
from .metrics import paired_delta
from .seal import DEFAULT, SEEDS, development, digest, read_json, write_json
from .train import VALIDATION

CANDIDATES = BASELINES + VARIANTS
MODES = ("raw", "calibrated")
CONTRASTS = (
    ("history", "snapshot"),
    ("summary", "snapshot"),
    ("trees", "summary"),
    ("median_trees", "trees"),
    ("ordinal_trees", "trees"),
    ("dense", "history"),
    ("object_static", "entity_static"),
    ("object_static", "object_local"),
    ("object_weight", "object_static"),
    ("object_gate", "object_weight"),
    ("object_gate", "entity_gate"),
    ("object_gate", "trees"),
    ("object_gate", "median_trees"),
)


def members(name, seeds=SEEDS):
    return SEEDS[:1] if name in BASELINES else seeds


def directory(root, name, seed):
    return root / "models" / name / str(seed)


def read_report(root, name, seed):
    folder = directory(root, name, seed)
    report = read_json(folder / "report.json")
    if report["manifest"] != digest(root / "splits/manifest.json") or report["model"] != digest(
        folder / "weights.json.gz"
    ):
        raise ValueError("模型校验失败")
    if report["name"] != name or report["seed"] != seed:
        raise ValueError("模型目录不符")
    return report


def cached(root, name, seed, mode, part):
    with np.load(directory(root, name, seed) / "dev.npz", allow_pickle=False) as cache:
        return cache[mode + "_" + part]


def estimates(values):
    return {
        "mean": float(np.mean(values)),
        "sd": float(np.std(values, ddof=1)) if len(values) > 1 else None,
        "n": len(values),
    }


def summaries(reports, mode, parts):
    metrics = [r["metrics"][mode] for r in reports]
    overall = [np.mean([scores[p]["all"]["state"] for p in parts]) for scores in metrics]
    stat = estimates(overall)
    stat["intent"] = estimates(
        [np.mean([scores[p]["all"]["intent"] for p in parts]) for scores in metrics]
    )
    stat["primary"] = {p: estimates([s[p]["all"]["state"] for s in metrics]) for p in parts}

    def stats(name):
        by_part = {}
        for part in parts:
            values = [s[part]["all"]["tasks"][name] for s in metrics]
            by_part[part] = {"n": values[0]["n"], "missing": values[0]["missing"]}
            for key in (
                "loss",
                "mae_min",
                "ece",
                "accuracy",
                "tp",
                "fp",
                "fn",
                "tn",
                "fpr",
                "fnr",
                "prevalence",
                "avg_probability",
                "nll",
            ):
                numbers = [v[key] for v in values if v.get(key) is not None]
                if numbers:
                    by_part[part][key] = float(np.mean(numbers))
        return by_part

    stat["tasks"] = {k: stats(k) for k in TASKS}
    stat["slices"] = {
        p: {
            cut: {
                "n": metrics[0][p][cut]["n"],
                "state": estimates(
                    [s[p][cut]["state"] for s in metrics if s[p][cut]["state"] is not None]
                )
                if metrics[0][p][cut]["state"] is not None
                else None,
            }
            for cut in metrics[0][p]
        }
        for p in parts
    }
    return stat


def validation(root, seeds=SEEDS, names=CANDIDATES):
    candidates = {}
    for name in names:
        records = [read_report(root, name, seed) for seed in members(name, seeds)]
        result = {m: summaries(records, m, VALIDATION) for m in MODES}
        costs = [r["cost"] for r in records]
        options = {m: result[m]["mean"] for m in MODES}
        result.update(
            seeds=list(members(name, seeds)),
            mode=min(options, key=options.get),
            parameters=costs[0]["parameters"],
            weight_bytes=int(np.mean([c["bytes"] for c in costs])),
            mean_fit_seconds=float(np.mean([c["fit_s"] for c in costs])),
            inference_runtime="torch" if name in VARIANTS else "stdlib",
            inference={
                k: float(np.mean([c["inference"][k] for c in costs])) for k in ("p50_ms", "p95_ms")
            },
        )
        candidates[name] = result

    def loss(k):
        r = candidates[k]
        return r[r["mode"]]["mean"]

    order = sorted(candidates, key=loss)
    return {"rank": order, "best": order[0], "models": candidates}


def contrasts(partitions, forecasts, top):
    result = {}
    for a, b in dict.fromkeys((*CONTRASTS, (top, "trees"), (top, "object_gate"))):
        if a == b or a not in forecasts or b not in forecasts:
            continue
        result[a + " - " + b] = {
            k: paired_delta(d, forecasts[a][k], forecasts[b][k]) for k, d in partitions.items()
        }
    return result


def development_forecasts(root, models):
    return {
        name: {p: [cached(root, name, s, r["mode"], p) for s in r["seeds"]] for p in VALIDATION}
        for name, r in models.items()
    }


def compare(root, seeds=SEEDS):
    if (root / "opened.json").exists():
        raise PermissionError("最终评估已开始，请读取已有比较记录")
    result = validation(root, seeds)
    data = {k: development(root, k) for k in VALIDATION}
    result["contrasts"] = contrasts(data, development_forecasts(root, result["models"]), result["best"])
    write_json(root / "validation.json", result)
    print("candidate               n    raw   calibrated     σ        intent     variant")
    for name in result["rank"]:
        r = result["models"][name]
        s = r[r["mode"]]
        print(
            f"{name:21} {s['n']:3} {r['raw']['mean']:.6f}  {r['calibrated']['mean']:.6f}  {s['sd'] or 0:.6f}  {s['intent']['mean']:.6f}   {r['mode']}"
        )
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    cli.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    args = cli.parse_args()
    compare(args.root, args.seeds)
