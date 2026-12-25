"""Pluggable model boundary. Every degeneracy is reported explicitly to the experiment log."""

from dataclasses import dataclass

import numpy as np

from homelearn.contracts import Kind, Predictor
from homelearn.models.pfn import TabPFN
from homelearn.models.simple import Linear, Neighbors, Sklearn, Statistic

STATS = ("mean", "median", "last", "mode", "decay")
MODELS: dict[str, Predictor] = {
    **{name: Statistic(name) for name in STATS},
    "knn": Neighbors(),
    "linear": Linear(),
    **{name: Sklearn(name) for name in ("tree", "forest", "boost", "mlp")},
    "tabpfn": TabPFN(),
}


@dataclass(frozen=True)
class Prediction:
    values: np.ndarray
    fallback: str = ""
    columns: int = 0


def impute(x, q):
    clean = x.copy()
    test = q.copy()
    for j in range(x.shape[1]):
        if np.isnan(clean[:, j]).any() or np.isnan(test[:, j]).any():
            valid = clean[np.isfinite(clean[:, j]), j]
            center = np.median(valid) if len(valid) else 0.0
            clean[np.isnan(clean[:, j]), j] = center
            test[np.isnan(test[:, j]), j] = center
    usable = np.ptp(clean, axis=0) > 1.0e-7
    return np.ascontiguousarray(clean[:, usable]), np.ascontiguousarray(test[:, usable])


def run(name, x, y, q, kind: Kind) -> Prediction:
    model = MODELS[name]
    x, y, q = [np.asarray(a, dtype=float) for a in (x, y, q)]
    if (
        x.ndim != 2
        or q.ndim != 2
        or y.shape != (len(x),)
        or not len(y)
        or not len(q)
        or x.shape[1] != q.shape[1]
    ):
        raise ValueError("expected n by d, n, m by d")
    if not np.isfinite(y).all() or np.isinf(x).any() or np.isinf(q).any():
        raise ValueError("nonfinite inputs")
    if kind == Kind.CLF and not np.isin(y, [0.0, 1.0]).all():
        raise ValueError("binary targets required")
    if name not in STATS:
        if np.ptp(y) < 1e-8:
            return Prediction(np.full(len(q), y[0]), "one_label")
        if name == "tabpfn" and len(y) < 3:
            return Prediction(np.full(len(q), y.mean()), "too_short")
        x, q = impute(x, q)
        if not x.shape[1]:
            return Prediction(np.full(len(q), y.mean()), "no_variation")
    values = np.asarray(model.predict(x, y, q, kind), dtype=float)
    if values.shape != (len(q),) or not np.isfinite(values).all():
        raise ArithmeticError(f"{name} returned invalid predictions")
    if kind == Kind.CLF and np.any((values < 0) | (values > 1)):
        raise ArithmeticError("invalid probability")
    return Prediction(values, columns=0 if name in STATS else x.shape[1])
