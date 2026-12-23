"""Fit candidates, calibrate on a separate interval, evaluate only validation windows."""

from __future__ import annotations

import argparse
import gzip
import json
import platform
from pathlib import Path
from time import perf_counter

import numpy as np
import sklearn
from threadpoolctl import threadpool_limits

from omni.light import score_light
from omni.series import ACTION, INTENT, TASKS

from .baselines import BASELINES, Baseline
from .metrics import STATE_COUNT, grouped
from .seal import DEFAULT, SEEDS, development, digest, read_json, write_json
from .views import calibrate, fit_calibration

VALIDATION = ("val_time", "val_unseen")


def save_model(folder, artifact):
    path = folder / "weights.json.gz"
    payload = json.dumps(artifact, separators=(",", ":"), allow_nan=False).encode()
    path.write_bytes(gzip.compress(payload, compresslevel=6, mtime=0))
    return path


def open_model(folder):
    return json.loads(gzip.decompress((folder / "weights.json.gz").read_bytes()))


def timings(function, n=11):
    function()
    times = []
    for _ in range(n):
        start = perf_counter()
        function()
        times.append((perf_counter() - start) * 1000)
    return {"n": n, "p50_ms": float(np.median(times)), "p95_ms": float(np.quantile(times, 0.95))}


def record(root, folder, name, seed, artifact, calibrate_on, raw, validation, cost, **extra):
    folder.mkdir(parents=True, exist_ok=True)
    lines = fit_calibration(calibrate_on[0], calibrate_on[1])
    artifact["calibration"] = lines
    model = save_model(folder, artifact)
    manifest = digest(root / "splits/manifest.json")
    scores = {"raw": {}, "calibrated": {}}
    arrays = {}
    for mode in ("raw", "calibrated"):
        for key, part in validation.items():
            p = calibrate(raw[key], lines) if mode == "calibrated" else raw[key]
            arrays[mode + "_" + key] = p
            scores[mode][key] = grouped(part, p)
    np.savez_compressed(folder / "dev.npz", **arrays)
    summary = {
        "name": name,
        "seed": seed,
        "manifest": manifest,
        "metrics": scores,
        "state_tasks": list(TASKS[:STATE_COUNT]),
        "intent_tasks": list(INTENT),
        "cost": cost | {"bytes": model.stat().st_size},
        "model": digest(model),
        "python": platform.python_version(),
        "sklearn": sklearn.__version__,
        "numpy": np.__version__,
        **extra,
    }
    for mode in scores:
        summary[mode] = {
            k: float(np.mean([scores[mode][part]["all"][k] for part in VALIDATION]))
            for k in ("state", "intent")
        }
    write_json(folder / "report.json", summary)
    print(
        f"{name:20} {seed:5d} state {summary['raw']['state']:.5f} → {summary['calibrated']['state']:.5f}  intent {summary['calibrated']['intent']:.5f}  fit {cost['fit_s']:.2f}s",
        flush=True,
    )
    return summary


def fit_baseline(root, folder, name, seed, train, cal, val):
    start = perf_counter()
    m = Baseline(name, seed)
    m.fit(**train)
    elapsed = perf_counter() - start
    raw = {k: m.predict(d["x"], d["action"]) for k, d in val.items()}
    calibration = m.predict(cal["x"], cal["action"]), cal["y"]
    artifact = m.export()
    holdout = val["val_time"]
    sample = range(0, len(holdout["x"]), max(1, len(holdout["x"]) // 60))
    rows = holdout["x"][list(sample)].tolist()
    actions = holdout["action"][list(sample)]
    parity = np.array(
        [
            list(score_light(artifact, x, ACTION[a], calibrated=False).values())
            for x, a in zip(rows, actions, strict=True)
        ]
    )
    error = float(np.max(abs(parity - raw["val_time"][list(sample)])))
    if error > 1e-5:
        raise AssertionError(("portable mismatch", name, error))
    cost = dict(
        fit_s=elapsed,
        parameters=m.parameters,
        inference=timings(lambda: score_light(artifact, rows[0], "quiet", calibrated=False), n=31),
    )
    return record(
        root, folder, name, seed, artifact, calibration, raw, val, cost, export_max_error=error
    )


def run(root, names, seeds, **options):
    if (root / "selection.json").exists() or (root / "opened.json").exists():
        raise PermissionError("模型已锁定，请另用新的运行目录")
    if not seeds or len(set(seeds)) != len(seeds) or any(v <= 0 for v in options.values()):
        raise ValueError("训练配置无效")
    with threadpool_limits(limits=1):
        train = development(root, "fit")
        cal = development(root, "cal")
        val = {k: development(root, k) for k in VALIDATION}
        for seed in seeds:
            for name in names:
                # These estimators use full data and no random subsampling.
                # A deterministic fit is shared instead of counting it five times.
                deterministic = name in BASELINES
                actual_seed = SEEDS[0] if deterministic else seed
                folder = root / "models" / name / str(actual_seed)
                if (folder / "report.json").exists():
                    previous = read_json(folder / "report.json")
                    if previous["manifest"] != digest(root / "splits/manifest.json") or previous[
                        "model"
                    ] != digest(folder / "weights.json.gz"):
                        raise ValueError("已有模型校验失败")
                    if not deterministic and any(
                        previous["config"].get(k) != v for k, v in options.items()
                    ):
                        raise ValueError("训练预算发生变化，请另用新的运行目录")
                    continue
                if deterministic:
                    fit_baseline(root, folder, name, actual_seed, train, cal, val)
                else:
                    from .network import fit_network

                    fit_network(root, folder, name, actual_seed, train, cal, val, **options)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    cli.add_argument("--names", nargs="+", default=BASELINES)
    cli.add_argument("--seeds", nargs="+", type=int, default=SEEDS)
    cli.add_argument("--epochs", type=int, default=12)
    cli.add_argument("--batch", type=int, default=192)
    args = cli.parse_args()
    run(args.root, args.names, args.seeds, epochs=args.epochs, batch=args.batch)


if __name__ == "__main__":
    main()
