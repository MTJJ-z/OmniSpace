"""Pre-period, one-branch learners with household-separated nuisance folds."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from omni.d2 import FEATURES, FOLLOW, SLOTS
from omni.d2_policy import ARMS, MODELS, SCHEMA, agent, combine

from ..baselines import Baseline
from ..rare.models import binary, predict_head, rescale
from ..views import calibrate
from .effect import residual
from .population import Arrays, check_log, minutes

STEPS = 64
FOLDS = 4


def regressor(x, y, seed, *, linear=False):
    if len(y) < 30 or not np.isfinite(y).all():
        raise ValueError("训练样本不足")
    scaler = None
    if linear:
        scaler = StandardScaler().fit(x)
        fitted = Ridge(alpha=80).fit(scaler.transform(x), y)
    else:
        fitted = HistGradientBoostingRegressor(
            max_iter=STEPS,
            max_leaf_nodes=9,
            learning_rate=0.075,
            min_samples_leaf=36,
            l2_regularization=8.0,
            max_bins=32,
            early_stopping=False,
            random_state=seed,
        ).fit(x, y)
    return fitted, scaler


def regress(head, x):
    out = np.full(len(x), head["bias"], dtype=float)
    if "linear" in head:
        return out + x @ np.asarray(head["linear"])
    # Recompute the stored trees, so committing choices never requires a
    # pickle, in-memory training objects or unsealing any response file.
    rows = np.arange(len(x))
    for tree in head["trees"]:
        index, threshold, left, right, leaf = np.asarray(tree).T
        node = np.zeros(len(x), dtype=np.intp)
        for _ in range(len(tree)):
            active = left[node] != right[node]
            if not active.any():
                break
            r = rows[active]
            i = node[r]
            smaller = x[r, index[i].astype(int)] <= threshold[i]
            node[r] = np.where(smaller, left[i], right[i])
        else:
            raise ValueError("决策树有环")
        out += leaf[node]
    return out


def export(x, y, cx, seed, *, linear=False):
    fitted, scale = regressor(x, y, seed, linear=linear)
    branch = Baseline("summary" if linear else "trees", seed)
    branch.heads["duration2h"] = (float(y.mean()), fitted, scale)
    head = branch.export()["heads"]["duration2h"]
    expected = fitted.predict(scale.transform(cx) if linear else cx)
    np.testing.assert_allclose(regress(head, cx), expected, atol=1e-10, rtol=1e-12)
    return head


def crossfit(x, y, home, a, p, seed):
    """Construct DR targets using nuisance estimates trained on different homes."""
    if len(np.unique(home)) < FOLDS:
        raise ValueError("家庭分组不足")
    fold = np.unique(home, return_inverse=True)[1] % FOLDS
    fitted = np.full((2, len(x)), np.nan)
    sizes = []
    for j in range(FOLDS):
        target = fold == j
        sizes.append(int(len(np.unique(home[target]))))
        if np.intersect1d(home[target], home[~target]).size:
            raise ValueError("同户出现在训练和拟合目标中")
        for k in (0, 1):
            take = (~target) & (a == k)
            model, _ = regressor(x[take], y[take], seed + j)
            fitted[k, target] = np.clip(model.predict(x[target]), 0, FOLLOW)
    return residual(a, p, y, *fitted), sizes


def appraise(x, rating, cx, reference, seed):
    # rate is defined conditional on a received AND explicitly rated intervention.
    y = np.where(np.isfinite(rating), (rating == 1).astype(float), np.nan)
    cy = np.where(np.isfinite(reference), (reference == 1).astype(float), np.nan)
    if np.sum(np.isfinite(y)) < 30 or not np.isfinite(cy).any():
        raise ValueError("缺少明确评价")
    head, raw = binary(x, y, seed, tree=True, weight=1.0, steps=STEPS)
    scores = predict_head(head, cx)
    np.testing.assert_allclose(scores, raw(cx), atol=1e-11, rtol=1e-12)
    spec = {"kind": "trees", "head": head, "scale": [1.0, 0.0]}
    rescale(spec, scores, cy)
    return {**head, "scale": spec["scale"]}


def raw_scores(bundle, x):
    if list(FEATURES) != bundle["features"] or bundle["format"] != SCHEMA:
        raise ValueError("模型格式不一致")
    raw = {}
    for key, head in bundle["heads"].items():
        if key == "helpful":
            p = predict_head(head, x)
            raw[key] = calibrate(p[:, None], [head["scale"]])[:, 0]
        else:
            raw[key] = np.clip(regress(head, x), -FOLLOW if key == "contrast" else 0, FOLLOW)
    if not all(np.isfinite(a).all() for a in raw.values()):
        raise ValueError("模型预估失败")
    return raw


def prices(scores):
    """Opportunity cost of saving the budget, fitted on calibration contexts only."""
    matrix = scores.reshape(-1, SLOTS)
    value = matrix[:, -1].mean()
    thresholds = []
    for j in reversed(range(SLOTS - 1)):
        thresholds.insert(0, float(value))
        value = np.maximum(matrix[:, j], value).mean()
    return thresholds


def train(panel, log, cal, clog, seed):
    check_log(panel, log)
    check_log(cal, clog)
    if (
        panel.gate.any()
        or cal.gate.any()
        or np.intersect1d(panel.home, cal.home).size
        or panel.day.max() + 3 >= cal.day.min()
    ):
        raise ValueError("估计、校准样本必须按家庭与时间隔开")
    x = panel.x.reshape(-1, len(FEATURES)).astype(float)
    a = log.assigned.ravel()
    y = minutes(log.timing).ravel().astype(float)
    # Whole families for both partitions. No score used to price its own
    # prediction is used to train or calibrate a response model.
    split = len(cal.home) // 4 * 2
    calibration = cal.x[:split].reshape(-1, len(FEATURES)).astype(float)
    waiting = cal.x[split:].reshape(-1, len(FEATURES)).astype(float)
    heads = {}
    for k, ix in (("quiet", ~a), ("remind", a)):
        heads[k] = export(x[ix], y[ix], calibration, seed)
        heads["linear_" + k] = export(x[ix], y[ix], calibration, seed, linear=True)
    contrast, sizes = crossfit(x, y, np.repeat(panel.home, SLOTS), a, log.propensity.ravel(), seed)
    heads["contrast"] = export(x, contrast, calibration, seed)
    heads["helpful"] = appraise(x, log.rating.ravel(), calibration, clog.rating[:split].ravel(), seed)
    bundle = dict(
        seed=seed,
        format=SCHEMA,
        features=list(FEATURES),
        heads=heads,
        checks=dict(
            folds=sizes,
            contexts=len(x),
            rated=int(np.isfinite(log.rating).sum()),
            calibrated=int(np.isfinite(clog.rating[:split]).sum()),
            priced=len(waiting),
        ),
    )
    values = combine(raw_scores(bundle, waiting))
    bundle["prices"] = {k: prices(values[k]) for k in MODELS}
    return bundle


@dataclass(frozen=True)
class Plan(Arrays):
    selected: np.ndarray  # [members, arms] proposal number, or -1
    q0: np.ndarray
    q1: np.ndarray
    appraisal: np.ndarray

    def pick(self, arm):
        return self.selected[:, ARMS.index(arm)]


def replay(panel, bundle, through=SLOTS):
    """No household ranking. Inspect one opportunity at a time, skipping closed gates."""
    if type(through) is not int or not 0 <= through <= SLOTS:
        raise ValueError("决策游标越界")
    selected = np.full((len(panel.home), len(ARMS)), -1, dtype=np.int8)
    saved = {k: np.full(panel.gate.shape, np.nan) for k in ("quiet", "remind", "helpful")}
    for j in range(through):
        ix = np.flatnonzero(panel.gate[:, j] == 0)
        if not len(ix):
            continue
        x = panel.x[ix, j].astype(float)
        raw = raw_scores(bundle, x)
        for k in saved:
            saved[k][ix, j] = raw[k]
        scores = combine(raw)
        last = j == SLOTS - 1
        stop = dict(
            first=np.ones(len(x), dtype=bool), uniform=j >= panel.uniform[ix], agent=last | agent(x.T)
        )
        for k in MODELS:
            stop[k] = np.ones(len(ix), dtype=bool) if last else scores[k] >= bundle["prices"][k][j]
        take = np.column_stack([stop[k] for k in ARMS])
        selected[ix] = np.where(take & (selected[ix] < 0), j, selected[ix])
    if through == SLOTS and np.any(selected[~panel.gate.any(axis=1)] < 0):
        raise ValueError("相同机会下的尝试次数不足")
    return Plan(selected, *saved.values())
