"""Naive, linear, history, summary-feature and small tree baselines."""

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.preprocessing import StandardScaler

from omni.light import COPY
from omni.series import NAMES, REGRESSION, REVISION, TASKS

from .views import flatten, view_of

TREES = ("trees", "median_trees", "ordinal_trees")
GRID = (np.arange(24) + 0.5) / 24
BASELINES = ("mean", "persist", "snapshot", "history", "summary", *TREES)


class Baseline:
    def __init__(self, name, seed):
        if name not in BASELINES:
            raise ValueError(name)
        self.name = name
        self.seed = seed
        self.heads = {}
        self.parameters = 0

    def _design(self, x, action, drop=()):
        if self.name in ("mean", "persist"):
            return {}
        mode = "summary" if self.name in TREES else self.name
        return {
            view: flatten(x, action, strategy=mode, view=view, drop=drop)
            for view in ("typical", "future", "intent")
        }

    def fit(self, x, action, y):
        vectors = self._design(x, action)
        for i, name in enumerate(TASKS):
            ok = np.isfinite(y[:, i])
            observed = y[ok, i]
            avg = float(observed.mean()) if len(observed) else 0.5
            model = scaler = None
            if vectors and len(observed) >= 12 and np.ptp(observed) > 0:
                xfit = vectors[view_of(name)][ok].astype(np.float64)
                if self.name in TREES:
                    ordinal = self.name == "ordinal_trees" and name in REGRESSION
                    estimator = (
                        HistGradientBoostingRegressor
                        if name in REGRESSION and not ordinal
                        else HistGradientBoostingClassifier
                    )
                    model = estimator(
                        **(
                            {"loss": "absolute_error"}
                            if name in REGRESSION and self.name == "median_trees"
                            else {}
                        ),
                        learning_rate=0.075,
                        max_iter=56,
                        max_leaf_nodes=9,
                        monotonic_cst=([0] * xfit.shape[1] + [-1]) if ordinal else None,
                        min_samples_leaf=24 * len(GRID) if ordinal else 24,
                        l2_regularization=1.5,
                        max_bins=64,
                        early_stopping=False,
                        random_state=self.seed,
                    )
                    if ordinal:
                        # The mass at zero can stall absolute-gradient boosting.
                        # Learn exceedance at successive time horizons, using
                        # unit total weight per example, and take its median.
                        matrix = np.column_stack(
                            [np.repeat(xfit, len(GRID), axis=0), np.tile(GRID, len(xfit))]
                        )
                        target = (observed[:, None] > GRID).ravel()
                        model.fit(matrix, target, sample_weight=np.full(len(target), 1 / len(GRID)))
                    else:
                        model.fit(xfit, observed)
                    self.parameters += sum(len(a[0].nodes) for a in model._predictors)
                else:
                    scaler = StandardScaler().fit(xfit)
                    model = (
                        Ridge(alpha=120.0)
                        if name in REGRESSION
                        else LogisticRegression(C=0.035, max_iter=300, random_state=self.seed)
                    )
                    model.fit(scaler.transform(xfit), observed)
                    self.parameters += xfit.shape[1]
            self.parameters += 1
            self.heads[name] = (avg, model, scaler)

    def predict(self, x, action, drop=()):
        vectors = self._design(x, action, drop)
        out = []
        for name in TASKS:
            mean, model, scaler = self.heads[name]
            if model is None:
                p = np.full(len(x), mean)
                if self.name == "persist" and name in COPY and COPY[name] not in drop:
                    raw = x[:, -1, NAMES.index(COPY[name])]
                    p = np.where(raw[:, 1] > 0, raw[:, 0] > 0, mean)
            else:
                design = vectors[view_of(name)].astype(np.float64)
                if scaler is not None:
                    design = scaler.transform(design)
                if self.name == "ordinal_trees" and name in REGRESSION:
                    curves = np.array(
                        [
                            model.predict_proba(np.column_stack([design, np.full(len(x), t)]))[:, 1]
                            for t in GRID
                        ]
                    )
                    if np.any(np.diff(curves, axis=0) > 1e-6):
                        raise ValueError("时长超过阈值的概率不是单调曲线")
                    p = (curves >= 0.5).mean(axis=0)
                else:
                    p = (
                        model.predict(design).clip(0, 1)
                        if name in REGRESSION
                        else model.predict_proba(design)[:, 1]
                    )
            out.append(p)
        return np.column_stack(out)

    def export(self):
        heads = {}
        for name, (mean, model, scaler) in self.heads.items():
            if model is None:
                spec = {"bias": mean}
            elif scaler is not None:
                weights = model.coef_.ravel() / scaler.scale_
                spec = {
                    "bias": float(np.asarray(model.intercept_).ravel()[0] - weights @ scaler.mean_),
                    "linear": weights.astype(float).tolist(),
                }
            else:
                # Save thresholds and leaf values only, never a Python pickle.
                trees = []
                for tree in model._predictors:
                    trees.append(
                        [
                            [
                                int(row["feature_idx"]),
                                float(row["num_threshold"]),
                                int(row["left"]),
                                int(row["right"]),
                                float(row["value"]),
                            ]
                            for row in tree[0].nodes
                        ]
                    )
                spec = {"bias": float(model._baseline_prediction.ravel()[0]), "trees": trees}
                if self.name == "ordinal_trees" and name in REGRESSION:
                    spec["grid"] = GRID.tolist()
            heads[name] = spec
        return {
            "feature_version": REVISION,
            "tasks": list(TASKS),
            "format": "trees" if self.name in TREES else self.name,
            "heads": heads,
            **({"variant": self.name} if self.name in ("median_trees", "ordinal_trees") else {}),
        }
