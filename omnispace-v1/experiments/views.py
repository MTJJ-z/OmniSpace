"""Identical semantic tensors for all candidates. Metadata is never a shortcut."""

import numpy as np
from sklearn.linear_model import LogisticRegression

from omni.series import ACTION, FUTURE, HIDDEN_INDEX, HISTORY, NAMES, REGRESSION, TASKS


def masked(x, *, typical=False, drop=()):
    if not typical and not drop:
        return x
    a = x.copy()
    if typical:
        a[:, :, HIDDEN_INDEX] = 0
    for key in drop:
        a[:, :, NAMES.index(key)] = 0
    return a


def flatten(x, action, *, strategy="summary", view="future", drop=()):
    x = masked(x, typical=view == "typical", drop=drop)
    a = (
        np.eye(len(ACTION), dtype=np.float32)[action]
        if view == "future"
        else np.zeros((len(x), len(ACTION)), np.float32)
    )
    if strategy == "snapshot":
        return np.column_stack((x[:, -1].reshape(len(x), -1), a))
    if strategy == "history":
        return np.column_stack((x.reshape(len(x), -1), a))
    if strategy != "summary":
        raise ValueError("未知转换")
    history = x[:, :HISTORY]
    current = x[:, HISTORY:]
    past = history[:, :, :, 0].sum(1) / np.maximum(history[:, :, :, 1].sum(1), 1)
    # Preserve the masks of the fast path and missing rates of the slow path.
    return np.column_stack((current.reshape(len(x), -1), past, history[:, :, :, 1].mean(1), a))


def view_of(name):
    return "typical" if name == "typical" else "future" if name in FUTURE else "intent"


def curve(p):
    s = np.clip(p.astype(float), 1e-5, 1 - 1e-5)
    return np.log(s / (1 - s))


def fit_calibration(probability, y):
    """One-dimensional logistic recalibration. Never fit on a validation outcome."""
    config = []
    for i, name in enumerate(TASKS):
        yi = y[:, i]
        ok = np.isfinite(yi)
        values = yi[ok]
        a, b = 1.0, 0.0
        if (
            name not in REGRESSION
            and len(values) >= 60
            and min(values.sum(), len(values) - values.sum()) >= 8
        ):
            z = curve(probability[ok, i])
            if np.std(z) > 1e-6:
                head = LogisticRegression(C=0.5, max_iter=200).fit(z[:, None], values)
                a, b = float(head.coef_[0, 0]), float(head.intercept_[0])
                if not 0.05 < a < 4:
                    a, b = 1.0, 0.0
        config.append([a, b])
    return config


def calibrate(p, lines):
    a, b = np.asarray(lines).T
    z = np.clip(curve(p) * a + b, -20, 20)
    use = (a != 1) | (b != 0)
    return np.where(use[None, :], 1 / (1 + np.exp(-z)), p)
