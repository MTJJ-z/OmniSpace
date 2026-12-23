"""Naive, linear, history, summary-feature and small tree baselines."""

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.preprocessing import StandardScaler

from omni.light import COPY
from omni.series import NAMES, REGRESSION, REVISION, TASKS

from .views import flatten, view_of

BASELINES = ("mean", "persist", "snapshot", "history", "summary", "trees")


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
        mode = "summary" if self.name == "trees" else self.name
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
                if self.name == "trees":
                    estimator = (
                        HistGradientBoostingRegressor
                        if name in REGRESSION
                        else HistGradientBoostingClassifier
                    )
                    model = estimator(
                        learning_rate=0.075,
                        max_iter=56,
                        max_leaf_nodes=9,
                        min_samples_leaf=24,
                        l2_regularization=1.5,
                        max_bins=64,
                        early_stopping=False,
                        random_state=self.seed,
                    )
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
            heads[name] = spec
        return {"feature_version": REVISION, "tasks": list(TASKS), "format": self.name, "heads": heads}
