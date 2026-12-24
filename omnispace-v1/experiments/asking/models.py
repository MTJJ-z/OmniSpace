"""Small, portable response models. No device, messaging or identity inputs."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from omni.series import INTENT

from ..rare.models import binary, predict_head, rescale
from ..views import calibrate
from .branches import derive
from .population import CONTEXT, SLOTS, SURVEYS

MODELS = ("mean", "linear", "trees")
# (response classifier, penalty per unit risk among rated contacts, condition continuation on context)
STOPPING = {
    "linear": ("linear", 0.0, False),
    "trees": ("trees", 0.0, False),
    "conditional": ("linear", 0.0, True),
    "considerate": ("linear", 0.4, True),
    "tree_cost": ("trees", 0.4, True),
}
STEPS = 56


@dataclass(frozen=True)
class Logged:
    x: np.ndarray
    event: np.ndarray
    complaint: np.ndarray
    follow: np.ndarray
    answers: np.ndarray

    @classmethod
    def join(cls, panel, y):
        logged = panel.randomized[:, None] == np.arange(len(SLOTS))
        if not np.array_equal(logged, y.delivery >= 0) or (y.complaint[~logged] >= 0).any():
            raise ValueError("必须是每人一次的随机记录")
        # This target is the observed yield of a contact, never interest or consent.
        count = derive(panel, y).short[logged] > 0
        return cls(panel.x[logged], count.astype(float), y.complaint[logged], y.follow, y.ratings)

    def labels(self):
        yield "confirmed", self.x, self.event
        yield "disrupted", self.x, self.complaint
        for key in INTENT:
            yield key, self.follow, self.answers[:, SURVEYS.index(key)]


def fit_head(model, x, y, cx, cy, seed):
    known = np.where(y >= 0, y, np.nan)
    observed = int(np.isfinite(known).sum())
    if not observed:
        return {
            "kind": "missing",
            "head": {"rate": 0.5},
            "scale": [1.0, 0.0],
            "n": 0,
            "calibrated_n": 0,
        }
    if model == "mean":
        return {
            "kind": model,
            "head": {"rate": float(np.nanmean(known))},
            "scale": [1.0, 0.0],
            "n": observed,
            "calibrated_n": 0,
        }
    if model not in MODELS:
        raise ValueError(model)
    head, raw = binary(x, known, seed, tree=model == "trees", weight=1, steps=STEPS)
    portable = predict_head(head, cx)
    np.testing.assert_allclose(portable, raw(cx), rtol=1e-11, atol=1e-11)
    out = {
        "kind": model,
        "head": head,
        "scale": [1.0, 0.0],
        "n": observed,
        "calibrated_n": int((cy >= 0).sum()),
    }
    rescale(out, portable, np.where(cy >= 0, cy, np.nan))
    return out


def estimate(spec, x):
    p = predict_head(spec["head"], x)
    return calibrate(p[:, None], [spec["scale"]])[:, 0]


def heads(train, scale, seed):
    results = {}
    for model in MODELS:
        trained = {}
        for (key, x, y), (other, cx, cy) in zip(train.labels(), scale.labels(), strict=True):
            assert key == other
            trained[key] = fit_head(model, x, y, cx, cy, seed)
        results[model] = trained
    return results


def price(rule, x):
    y = np.full(len(x), rule["bias"], dtype=float)
    if "linear" in rule:
        y += x @ np.asarray(rule["linear"])
    return np.clip(y, rule["lower"], 1.0)


def future_prices(x, values, conditional, cost):
    # Estimate the value of waiting on a separate training cohort. Targets are
    # predictions at independent later openings, not their potential replies.
    assert values.shape == x.shape[:2] and x.shape[1] == len(SLOTS)
    realized = values[:, -1].copy()
    rules = []
    for j in reversed(range(len(SLOTS) - 1)):
        feature = x[:, j].astype(float)
        rule = {"bias": float(realized.mean()), "lower": -cost}
        if conditional:
            scaler = StandardScaler().fit(feature)
            ridge = Ridge(alpha=80).fit(scaler.transform(feature), realized)
            weights = ridge.coef_ / scaler.scale_
            rule.update(linear=weights.tolist(), bias=float(ridge.intercept_ - weights @ scaler.mean_))
            np.testing.assert_allclose(
                price(rule, feature),
                np.clip(ridge.predict(scaler.transform(feature)), -cost, 1),
                atol=1e-10,
            )
        realized = np.where(values[:, j] >= price(rule, feature), values[:, j], realized)
        rules.insert(0, rule)
    return rules


def response_scores(classifiers, x):
    return {
        name: (estimate(head["confirmed"], x), estimate(head["disrupted"], x))
        for name, head in classifiers.items()
    }


def fit(train, scale, wait_panel, seed):
    classifiers = heads(train, scale, seed)
    x = wait_panel.x
    if wait_panel.gate.any():
        raise ValueError("估计后续机会需要预先约定的完整窗口")
    scores = response_scores(classifiers, x.reshape(-1, len(CONTEXT)))
    rules = {}
    for arm, (method, cost, conditional) in STOPPING.items():
        reply, disrupted = scores[method]
        value = (reply - cost * disrupted).reshape(x.shape[:2])
        rules[arm] = future_prices(x, value, conditional, cost)
    return {"heads": classifiers, "prices": rules, "seed": seed, "features": list(CONTEXT)}
