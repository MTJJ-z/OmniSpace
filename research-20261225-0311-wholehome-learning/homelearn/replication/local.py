"""Local temperature methods. The prediction interface has no access to future actions."""

import numpy as np


def indoor5(train_temperature, train_label, current_temperature, *, binary=False):
    past = np.asarray(train_temperature, dtype=float)
    labels = np.asarray(train_label, dtype=float)
    query = np.asarray(current_temperature, dtype=float)
    if (
        past.ndim != 1
        or query.ndim != 1
        or len(past) < 5
        or past.shape != labels.shape
        or not all(np.isfinite(a).all() for a in (past, labels, query))
    ):
        raise ValueError("expected at least five finite, aligned records")
    if binary and not np.isin(labels, [0, 1]).all():
        raise ValueError("binary start expected")
    distances = np.abs(query[:, None] - past[::-1])
    indices = np.argsort(distances, axis=1, kind="stable")[:, :5]
    selected = labels[::-1][indices]
    return selected.mean(axis=1) if binary else np.median(selected, axis=1)


def mode_median(train_temperature, train_setpoint, train_mode, current_temperature):
    x = np.asarray(train_temperature, dtype=float)
    y = np.asarray(train_setpoint, dtype=float)
    m = np.asarray(train_mode, dtype=float)
    q = np.asarray(current_temperature, dtype=float)
    if (
        x.ndim != 1
        or q.ndim != 1
        or not len(x)
        or x.shape != y.shape
        or x.shape != m.shape
        or not np.isin(m, [0, 1]).all()
        or not all(np.isfinite(a).all() for a in (x, y, q))
    ):
        raise ValueError("invalid labeled temperature history")
    modes = np.unique(m)
    centers = np.array([np.median(x[m == mode]) for mode in modes])
    targets = np.array([np.median(y[m == mode]) for mode in modes])
    closest = np.argmin(np.abs(q[:, None] - centers), axis=1)
    return targets[closest]


def routed(train_mode, train_setpoint, pfn):
    if (
        len(train_mode) != len(train_setpoint)
        or not len(train_mode)
        or not np.isin(train_mode, [0, 1]).all()
    ):
        raise ValueError("invalid mode history")
    if len(np.unique(train_mode)) == 1:
        return np.full(len(pfn), np.median(train_setpoint))
    return np.array(pfn, dtype=float)
