"""Second-stage goal, delivered-feedback and timing classifiers on locked features."""

from __future__ import annotations

import argparse
from pathlib import Path
from time import perf_counter

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from omni.preference import compact, predict_preference
from omni.series import INTENT

from .compare import directory, read_report
from .metrics import task_score
from .network import Forecast
from .seal import DEFAULT, SEEDS, development, read_json, write_json
from .train import VALIDATION, open_model

ENCODER = "object_gate"
FEATURES = ("frozen", "compact")


def embedded(spec, x):
    import torch

    torch.set_num_threads(1)
    net = Forecast.restore(spec)
    net.requires_grad_(False)
    with torch.inference_mode():
        return (
            torch.cat([net.encoder(t) for t in torch.as_tensor(x, dtype=torch.float32).split(256)])
            .numpy()
            .astype(float)
        )


def design(spec, x):
    if spec is None:
        return np.asarray([compact(v) for v in x], dtype=float)
    return embedded(spec, x)


def fit(x, y):
    lines = []
    for code, labels in zip(INTENT, y[:, -len(INTENT) :].T, strict=True):
        ok = np.isfinite(labels)
        vector = x[ok]
        labels = labels[ok]
        if len(labels) >= 12 and np.ptp(labels) > 0:
            scaler = StandardScaler().fit(vector)
            # Use fewer effective degrees of freedom for the scarce delivered ratings.
            cls = LogisticRegression(C=0.006, max_iter=300, random_state=SEEDS[0]).fit(
                scaler.transform(vector), labels
            )
            w = cls.coef_.ravel() / scaler.scale_
            bias = float(cls.intercept_[0] - w @ scaler.mean_)
        else:
            w = np.zeros(x.shape[1])
            bias = float(np.log((1 + labels.sum()) / (1 + len(labels) - labels.sum())))
        lines.append({"task": code, "bias": bias, "weight": w.tolist(), "observed": len(labels)})
    return lines


def predict(spec, x, graph):
    z = design(graph if spec["feature"] == "frozen" else None, x)
    lines = spec["lines"]
    logits = z @ np.asarray([r["weight"] for r in lines]).T + np.asarray([r["bias"] for r in lines])
    return 1 / (1 + np.exp(-np.clip(logits, -40, 40)))


def score(y, p):
    return {
        k: task_score(a, b, details=True)
        for k, a, b in zip(INTENT, y[:, -len(INTENT) :].T, p.T, strict=True)
    }


def encoder(root, seed, required):
    if not required:
        return None, None
    expected = read_report(root, ENCODER, seed)["model"]
    return open_model(directory(root, ENCODER, seed)), expected


def run(root, seeds=SEEDS):
    if (root / "selection.json").exists() or (root / "opened.json").exists():
        raise PermissionError("已封版")
    train = development(root, "fit")
    dev = {k: development(root, k) for k in VALIDATION}
    reports = {}
    with threadpool_limits(limits=1):
        for key in FEATURES:
            for seed in seeds if key == "frozen" else SEEDS[:1]:
                graph, digest = encoder(root, seed, key == "frozen")
                then = perf_counter()
                lines = fit(design(graph, train["x"]), train["y"])
                seconds = perf_counter() - then
                spec = dict(
                    feature=key,
                    lines=lines,
                    encoder=ENCODER if graph else None,
                    model=digest,
                    seed=seed,
                )
                checks = {}
                for k, data in dev.items():
                    p = predict(spec, data["x"], graph)
                    portable = np.array(
                        [
                            list(predict_preference(spec, x, graph).values())
                            for x in data["x"][:32].tolist()
                        ]
                    )
                    error = float(abs(p[:32] - portable).max())
                    if error > 1e-5:
                        raise ValueError("独立头加载有偏差")
                    checks[k] = score(data["y"], p)
                if graph and encoder(root, seed, True)[1] != digest:
                    raise ValueError("共享模型改变")
                loss = float(
                    np.mean(
                        [
                            v["loss"]
                            for d in checks.values()
                            for v in d.values()
                            if v["loss"] is not None
                        ]
                    )
                )
                print(key, seed, round(loss, 6), flush=True)
                reports.setdefault(key, []).append(
                    {"spec": spec, "metrics": checks, "loss": loss, "fit_s": seconds}
                )
    best = min(reports, key=lambda k: np.mean([r["loss"] for r in reports[k]]))
    out = {"best": best, "heads": reports}
    write_json(root / "heads.json", out)
    return out


def forecasts(root, parts):
    report = read_json(root / "heads.json")
    outputs = {}
    for k, items in report["heads"].items():
        rows = []
        for run in items:
            spec = run["spec"]
            graph, digest = encoder(root, spec["seed"], spec["feature"] == "frozen")
            if digest != spec["model"]:
                raise ValueError("冻结模型已改变")
            rows.append({p: predict(spec, d["x"], graph) for p, d in parts.items()})
        outputs[k] = rows
    return outputs


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    cli.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    args = cli.parse_args()
    run(args.root, args.seeds)
