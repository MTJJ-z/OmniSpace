"""Fit and export binary models using development observations only."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from omni import rare
from omni.series import ACTION, NAMES, REVISION, TASKS

from ..baselines import Baseline
from ..views import calibrate, curve, flatten

CANDIDATES = (
    "mean",
    "persist",
    "bins",
    "linear",
    "trees",
    "weighted",
    "compact",
    "compact_tree",
    "path",
    "path_tree",
)
NAIVE = ("mean", "persist", "bins")
SMALL = ("compact", "compact_tree", "path", "path_tree")
TREES = ("trees", "weighted", "compact_tree", "path_tree")
OUTCOME = TASKS.index("on2h")
REOPEN = TASKS.index("reopen2h")


@dataclass(frozen=True)
class Inputs:
    wide: np.ndarray
    compact: np.ndarray
    heat: np.ndarray
    action: np.ndarray

    @classmethod
    def build(cls, x, action):
        if np.any(action < 0) or np.any(action >= len(ACTION)):
            raise ValueError("分支越界")
        wide = flatten(x, action)
        small = np.asarray([rare.compact(row) for row in wide], dtype=np.float32)
        current = x[:, -1, NAMES.index("heating"), :]
        heat = np.where(current[:, 1] > 0, current[:, 0] > 0, 2)
        return cls(wide, small, heat, action)


def targets(table):
    return table["y"][:, [OUTCOME, REOPEN]].astype(np.float64)


def rules(data, labels, average):
    observed = np.isfinite(labels)
    result = []
    for i in range(3):
        row = []
        for j in range(len(ACTION)):
            subset = labels[observed & (data.heat == i) & (data.action == j)]
            row.append(float((subset.sum() + average * 40) / (len(subset) + 40)))
        result.append(row)
    return result


def binary(x, y, seed, *, tree, weight, steps):
    valid = np.isfinite(y)
    y = y[valid]
    if len(y) == 0 or np.ptp(y) == 0:
        p = float((y.sum() + 1) / (len(y) + 2))
        return {"rate": p}, lambda matrix: np.full(len(matrix), p)
    x = x[valid].astype(np.float64)
    scaler = None
    if tree:
        estimator = HistGradientBoostingClassifier(
            learning_rate=0.075,
            max_iter=steps,
            max_leaf_nodes=9,
            min_samples_leaf=24,
            l2_regularization=1.5,
            max_bins=64,
            early_stopping=False,
            random_state=seed,
        )
        weights = None
        if weight > 1:
            weights = np.where(y > 0, weight, 1.0)
            weights /= weights.mean()
        estimator.fit(x, y, sample_weight=weights)

        def score(matrix):
            return estimator.predict_proba(matrix)[:, 1]
    else:
        scaler = StandardScaler().fit(x)
        estimator = LogisticRegression(C=0.035, max_iter=300, random_state=seed)
        estimator.fit(scaler.transform(x), y)

        def score(matrix):
            return estimator.predict_proba(scaler.transform(matrix.astype(np.float64)))[:, 1]

    # Same JSON thresholds and folded linear scaling as the main study.
    bundle = Baseline("trees" if tree else "summary", seed)
    bundle.heads["on2h"] = (float(y.mean()), estimator, scaler)
    return bundle.export()["heads"]["on2h"], score


def fit(name, data, labels, seed):
    if name not in CANDIDATES:
        raise ValueError("未知对照")
    y, reopen = labels.T
    avg = float(np.nanmean(y))
    result = dict(
        kind=name,
        version=[REVISION, rare.PROTOCOL],
        compact=name in SMALL,
        rate=avg,
        scale=[1.0, 0.0],
        heads=[],
    )
    if name in NAIVE:
        if name == "bins":
            result["bins"] = rules(data, y, avg)
        return result, lambda inputs: forward(result, inputs, raw=True)

    matrix = data.compact if name in SMALL else data.wide
    if name in ("path", "path_tree"):
        # Auxiliary answers supervise separate heads. At prediction time the
        # branch *probability* comes from x, never from the realised trajectory.
        stages = [
            (reopen, 18),
            (np.where(reopen == 0, y, np.nan), 19),
            (np.where(reopen == 1, y, np.nan), 19),
        ]
    else:
        stages = [(y, 56)]
    fitted = []
    for target, steps in stages:
        spec, predict = binary(
            matrix,
            target,
            seed,
            tree=name in TREES,
            weight=8 if name == "weighted" else 1,
            steps=steps,
        )
        result["heads"].append(spec)
        fitted.append(predict)

    def estimate(d):
        return rare.combine([f(d.compact if name in SMALL else d.wide) for f in fitted])

    return result, estimate


def rescale(model, p, y):
    if model["kind"] in NAIVE:
        return
    ok = np.isfinite(y)
    z = curve(p[ok])
    truth = y[ok]
    if min(truth.sum(), len(truth) - truth.sum()) < 5 or np.std(z) < 1e-8:
        return
    lr = LogisticRegression(C=0.5, max_iter=300).fit(z[:, None], truth)
    a, b = float(lr.coef_[0, 0]), float(lr.intercept_[0])
    if 0.01 < a < 6:
        model["scale"] = [a, b]


def predict_head(head, x):
    if "rate" in head:
        return np.full(len(x), head["rate"])
    score = np.full(len(x), head["bias"], dtype=float)
    if "linear" in head:
        score += x @ np.asarray(head["linear"])
    else:
        for tree in head["trees"]:
            index, threshold, left, right, leaf = np.asarray(tree).T
            pointer = np.zeros(len(x), dtype=int)
            rows = np.arange(len(x))
            for _ in range(len(tree)):
                node = pointer[rows]
                live = left[node] != right[node]
                if not live.any():
                    break
                rows = rows[live]
                node = node[live]
                smaller = x[rows, index[node].astype(int)] <= threshold[node]
                pointer[rows] = np.where(smaller, left[node], right[node])
            else:
                raise ValueError("树有环")
            score += leaf[pointer]
    return 1 / (1 + np.exp(-np.clip(score, -40, 40)))


def forward(model, data, *, raw=False):
    name = model["kind"]
    if name == "mean":
        return np.full(len(data.wide), model["rate"])
    if name == "persist":
        return np.where(data.heat < 2, data.heat, model["rate"])
    if name == "bins":
        return np.asarray(model["bins"])[data.heat, data.action]
    matrix = data.compact if model["compact"] else data.wide
    p = rare.combine([predict_head(h, matrix) for h in model["heads"]])
    if raw:
        return p
    return calibrate(p[:, None], [model["scale"]])[:, 0]
