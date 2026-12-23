"""Portable inference for the small baselines. No ML runtime or pickle required."""

from __future__ import annotations

import gzip
import json
import math
import struct
from pathlib import Path

from .series import ACTION, FUTURE, HISTORY, NAMES, REGRESSION, REVISION, TASKS, select_view

COPY = {
    "on10s": "heating",
    "on2h": "heating",
    "bath5m": "bath_occupied",
    "play5m": "playing",
    "duration2h": "heating",
}


def load_model(path):
    with gzip.open(Path(path), "rt", encoding="utf8") as f:
        model = json.load(f)
    if model.get("feature_version") != REVISION or tuple(model.get("tasks", ())) != TASKS:
        raise ValueError("模型版本不兼容")
    return model


def logistic(z):
    return 1 / (1 + math.exp(-max(-40, min(40, z))))


def adjust(p, params):
    a, b = params
    if a == 1 and b == 0:
        return p
    q = max(1e-5, min(1 - 1e-5, p))
    return logistic(a * math.log(q / (1 - q)) + b)


def single(value):
    return struct.unpack("!f", struct.pack("!f", value))[0]


def flatten_one(x, key, action, view):
    if action not in ACTION:
        raise ValueError("没有这个模拟分支")
    tail = [float(view == "future" and action == k) for k in ACTION]
    steps = x[-1:] if key == "snapshot" else x[HISTORY:] if key == "summary" else x
    features = [f for step in steps for row in step for f in row]
    if key == "summary":
        counts = [sum(t[i][1] for t in x[:HISTORY]) for i in range(len(NAMES))]
        # Match float32 reductions of the trainer at split boundaries. A
        # one-ULP difference can send an entire tree down a different branch.
        for i, n in enumerate(counts):
            total = 0.0
            for step in x[:HISTORY]:
                total = single(total + step[i][0])
            features.append(single(total / max(1, n)))
        features.extend(single(n / HISTORY) for n in counts)
    return features + tail


def tree_value(nodes, x):
    current = 0
    while True:
        index, threshold, left, right, value = nodes[current]
        if left == right:
            return value
        current = left if x[index] <= threshold else right


def score_light(model, x, action="quiet", *, drop=(), calibrated=True):
    """Recompute each view from observations, even when called for another branch."""
    design = model["format"]
    if design not in ("mean", "persist", "snapshot", "history", "summary", "trees"):
        raise ValueError("不支持的轻量模型")
    outputs = {}
    evidence = [
        [[single(value) for value in row] for row in step] for step in select_view(x, drop=drop)
    ]
    vectors = {}
    for i, name in enumerate(TASKS):
        spec = model["heads"][name]
        view = "typical" if name == "typical" else "future" if name in FUTURE else "intent"
        p = spec["bias"]
        if design == "persist" and name in COPY:
            item = evidence[-1][NAMES.index(COPY[name])]
            if item[1]:
                p = float(item[0] > 0)
        if "linear" in spec or "trees" in spec:
            if view not in vectors:
                clean = select_view(evidence, typical=view == "typical")
                vectors[view] = flatten_one(
                    clean, "summary" if design == "trees" else design, action, view
                )
            values = vectors[view]
            if "linear" in spec:
                p += sum(a * b for a, b in zip(spec["linear"], values, strict=True))
            elif "grid" in spec:
                # Monotone exceedance probabilities allow binary search for the median.
                grid = spec["grid"]
                lo, hi = 0, len(grid)
                while lo < hi:
                    mid = (lo + hi) // 2
                    v = values + [grid[mid]]
                    threshold = p + sum(tree_value(t, v) for t in spec["trees"])
                    if threshold >= 0:
                        lo = mid + 1
                    else:
                        hi = mid
                p = lo / len(grid)
            else:
                p += sum(tree_value(tree, values) for tree in spec["trees"])
            p = max(0.0, min(1.0, p)) if name in REGRESSION else logistic(p)
        outputs[name] = adjust(p, model["calibration"][i]) if calibrated else p
    return outputs
