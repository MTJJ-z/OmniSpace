"""Pack verifiable public aggregate scores and first-seed weights for the offline application."""

from __future__ import annotations

import argparse
import gzip
import json
import shutil
import statistics
from pathlib import Path

from experiments.compare import directory
from experiments.protocol import verify
from experiments.seal import DEFAULT, TEST, digest, read_json, write_json

ROOT = Path(__file__).resolve().parents[1]


def freeze(root, dest):
    result = verify(root)
    plan = read_json(root / "selection.json")
    if plan["pilot"]:
        raise ValueError("不能发布冒烟权重")
    dev = read_json(root / "validation.json")
    audit = read_json(root / "audit.json")
    ablation = read_json(root / "evaluation/ablation.json")
    inquiries = read_json(root / "evaluation/heads-and-policy.json")
    quotas = read_json(root / "evaluation/same-budget.json")
    classifiers = read_json(root / "heads.json")
    target = plan["state"]
    seed = plan["display_seed"]
    dest.mkdir(exist_ok=True, parents=True)
    models = {}
    catalogue = {}
    for name in dev["rank"]:
        r = dev["models"][name]
        d = directory(root, name, seed)
        spec = dest / (name + ".json.gz")
        shutil.copyfile(d / "weights.json.gz", spec)
        score = result["scores"][name]
        latency = audit[name]
        by_split = {}
        for split in TEST:
            tasks = {}
            for q, values in score["tasks"].items():
                table = dict(values[split])
                top = [z[split][q] for z in quotas[name] if q in z[split]]
                if top:
                    table["budget"] = dict(
                        k=top[0]["k"],
                        tp=statistics.mean(t["tp"] for t in top),
                        positives=top[0]["positives"],
                    )
                tasks[q] = table
            by_split[split] = dict(
                tasks=tasks,
                primary=score["primary"][split],
                slices={
                    k: {"n": v["n"], "loss": v["state"]["mean"] if v["state"] else None}
                    for k, v in score["slices"][split].items()
                },
            )
        catalogue[name] = dict(mode=r["mode"], sha256=digest(spec))
        models[name] = dict(
            name=name,
            n=len(r["seeds"]),
            calibration=r["mode"],
            validation=r[r["mode"]]["mean"],
            test=score["mean"],
            std=score["sd"],
            raw=r["raw"]["mean"],
            calibrated=r["calibrated"]["mean"],
            train_seconds=r["mean_fit_seconds"],
            parameters=r["parameters"],
            weight_bytes=r["weight_bytes"],
            runtime={k: statistics.mean(c["timing"][k] for c in latency) for k in ("p50_ms", "p95_ms")},
            splits=by_split,
        )
    heads = {k: v[0]["spec"] for k, v in classifiers["heads"].items()}
    for v in heads.values():
        if v["model"] and v["model"] != catalogue[v["encoder"]]["sha256"]:
            raise ValueError("独立头绑定失效")
    write_json(dest / "heads.json", heads)
    studies = {}
    for split, val in inquiries.items():
        arms = {}
        for name, d in val["arms"].items():
            methods = {}
            for k, runs in d["methods"].items():
                metrics = {}
                for task in ("goal", "value", "delay10"):
                    rows = [run["declared"][task] for run in runs]
                    metrics[task] = {"n": rows[0]["n"]}
                    for key in ("coverage", "accuracy_on_decided", "loss", "fp", "fn", "ece"):
                        nums = [r[key] for r in rows if r.get(key) is not None]
                        metrics[task][key] = statistics.mean(nums) if nums else None
                for group in ("review", "shadow"):
                    measures = [m["synthetic_oracle"]["all"][group] for m in runs]
                    metrics[group] = {
                        key: statistics.mean(m[key] for m in measures)
                        for key in ("n", "fp", "fn", "tp", "tn")
                    }
                metrics["paired_n"] = runs[0]["review_on_both_declared"]["n"]
                methods[k] = metrics
            arms[name] = {"counts": d["inquiries"], "methods": methods}
        studies[split] = arms
    evidence = dict(
        selection=digest(root / "selection.json"),
        results=digest(root / "evaluation/results.json"),
        seed=seed,
        default=target,
        diagnostic=classifiers["best"],
        order=dev["rank"],
        models=models,
        ablations=ablation,
        comparisons=result["contrasts"],
        policies=studies,
        partitions=read_json(root / "splits/manifest.json")["partitions"],
    )
    data = dest / "evidence.json.gz"
    data.write_bytes(
        gzip.compress(json.dumps(evidence, allow_nan=False, separators=(",", ":")).encode(), mtime=0)
    )
    write_json(
        dest / "catalogue.json",
        dict(
            seed=seed,
            default=target,
            diagnostic=classifiers["best"],
            models=catalogue,
            evidence=digest(data),
            heads=digest(dest / "heads.json"),
            selection=evidence["selection"],
        ),
    )
    print(f"{len(catalogue)} models · seed {seed} · {target} · {classifiers['best']}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    cli.add_argument("--out", type=Path, default=ROOT / "data/models")
    args = cli.parse_args()
    freeze(args.root, args.out)
