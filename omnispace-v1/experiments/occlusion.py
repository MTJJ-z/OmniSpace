"""Inference-time ablations. Deltas are sensitivity to missing inputs, not causal effects."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from omni.graph import BLOCKS
from omni.series import HISTORY, RELATIONS, TASKS

from .compare import cached, directory, read_report
from .inference import Predictor
from .metrics import evaluate
from .seal import DEFAULT, development, read_json, write_json
from .train import VALIDATION, open_model

GROUPS = {
    "cross_room": ("cross_room", "watch_context"),
    "spatial": ("measures", "conditions", "affects", "context", "cross_room"),
    "usage": ("history", "watch_context", "time", "playback", "viewer"),
    "heating": ("load", "meter", "affects", "context", "climate", "history", "watch_context"),
}
EDGES = {f"{src}>{dst}": (i,) for i, (src, dst, _) in enumerate(RELATIONS)}
EDGES.update(
    {
        "group:" + g: tuple(i for i, (_, _, r) in enumerate(RELATIONS) if r in rs)
        for g, rs in GROUPS.items()
    }
)
EDGES["group:all"] = tuple(range(len(RELATIONS)))
SIGNALS = {
    "meter": ("power",),
    "heater": ("heating",),
    "related": ("power", "heating", "return30"),
    "bath": ("humidity", "bath_occupied", "door", "water", "drying", "end_age"),
    "time": ("late", "weekend", "elapsed_play", "end_age"),
    "climate": ("temperature", "outside", "humidity"),
    "observed": ("playing", "living_occupied", "bath_occupied", "water", "heating", "power"),
    "earlier_nights": (),
}
GRAPH = "object_gate"


def shift(y, p, base):
    s = evaluate(y, p)
    return [
        s["state"] - base["state"],
        *[
            s["tasks"][k]["loss"] - base["tasks"][k]["loss"]
            if s["tasks"][k]["loss"] is not None
            else np.nan
            for k in TASKS
        ],
    ]


def single(net, data, base, mode, *, edges):
    x, a, y = (data[k] for k in ("x", "action", "y"))
    monitor = [] if edges else None
    p = net(x, a, mode, monitor=monitor)
    if np.max(abs(p - base)) > 1e-6:
        raise ValueError("重放时基准不一致")
    scores = evaluate(y, p)
    results = {}
    weights = None
    if edges:
        activation = np.concatenate(
            [
                np.stack([v.numpy() for v in monitor[i : i + BLOCKS]]).mean(0)
                for i in range(0, len(monitor), BLOCKS)
            ]
        )
        weights = np.stack(
            [activation.mean(0), activation.std(0), activation.min(0), activation.max(0)], axis=1
        )
        for name, drop in EDGES.items():
            prob = net(x, a, mode, edge_drop=drop)
            results[name] = shift(y, prob, scores)
    for key, drop in SIGNALS.items():
        features = x
        if key == "earlier_nights":
            features = x.copy()
            features[:, :HISTORY] = 0
        prob = net(features, a, mode, drop=drop)
        if key == "related" and np.max(abs(prob[:, 0] - p[:, 0])) > 1e-6:
            raise ValueError("同源遮挡后通常状态发生变化")
        results["input:" + key] = shift(y, prob, scores)
    return results, weights


def evaluate_ablations(root, data, models, base, probe):
    report = {
        "graph": GRAPH,
        "axes": ["state", *TASKS],
        "edge_sets": EDGES,
        "signal_sets": SIGNALS,
        "models": {},
    }
    for name in dict.fromkeys((GRAPH, probe)):
        setting = models[name]
        by_part = {}
        for part, d in data.items():
            trials = []
            scales = []
            for seed, ref in zip(setting["seeds"], base[name][part], strict=True):
                read_report(root, name, seed)
                net = Predictor(open_model(directory(root, name, seed)))
                r, weights = single(net, d, ref, setting["mode"], edges=name == GRAPH)
                trials.append(r)
                if weights is not None:
                    scales.append(weights)
                print("probe", name, part, seed, flush=True)
            view = {}
            for key in trials[0]:
                matrix = np.asarray([r[key] for r in trials])
                view[key] = {
                    "delta": [float(c.mean()) if np.isfinite(c).all() else None for c in matrix.T],
                    "individual": [float(v) for v in matrix[:, 0]],
                }
            saved = {"trials": view, "mode": setting["mode"], "seeds": setting["seeds"]}
            if scales:
                saved["modulation"] = {
                    e: {
                        "mean": float(np.mean(t[:, 0])),
                        "mean_within_sd": float(np.mean(t[:, 1])),
                        "min": float(t[:, 2].min()),
                        "max": float(t[:, 3].max()),
                    }
                    for e, t in zip(
                        list(EDGES)[: len(RELATIONS)],
                        np.asarray(scales).transpose(1, 0, 2),
                        strict=True,
                    )
                }
            by_part[part] = saved
        report["models"][name] = by_part
    return report


def develop(root):
    if (root / "opened.json").exists():
        raise PermissionError("已开封")
    chosen = read_json(root / "validation.json")
    data = {k: development(root, k) for k in VALIDATION}
    names = tuple(dict.fromkeys((GRAPH, chosen["best"])))
    models = {k: chosen["models"][k] for k in names}
    raw = {
        n: {p: [cached(root, n, s, r["mode"], p) for s in r["seeds"]] for p in VALIDATION}
        for n, r in models.items()
    }
    report = evaluate_ablations(root, data, models, raw, chosen["best"])
    write_json(root / "dev-ablations.json", report)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    develop(cli.parse_args().root)
