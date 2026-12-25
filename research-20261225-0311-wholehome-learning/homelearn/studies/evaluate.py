"""Fit and score a fixed forecast block without updating on the held-out outcomes."""

import warnings
from time import perf_counter_ns

import numpy as np

from homelearn.contracts import Kind, Task
from homelearn.models.registry import run


def scores(task, truth, prediction):
    error = prediction - truth
    if task.kind == Kind.CLF:
        decision = prediction >= 0.5
        return {
            "loss": float(np.mean(error**2)),
            "accuracy": float(np.mean(decision == truth)),
            "bias": float(error.mean()),
            "rmse": float(np.sqrt(np.mean(error**2))),
        }
    tolerance = 1 if task == Task.TEMP else 10
    return {
        "loss": float(np.mean(np.abs(error))),
        "accuracy": float(np.mean(np.abs(error) <= tolerance)),
        "bias": float(error.mean()),
        "rmse": float(np.sqrt(np.mean(error**2))),
    }


def fit(history, window, model, features, matrix):
    task = window.task
    train, future = window.train, window.future
    y = history.data[task.value][train].astype(float)
    query = matrix[future]
    with warnings.catch_warnings(record=True) as events:
        warnings.simplefilter("always")
        started = perf_counter_ns()
        result = run(model, matrix[train], y, query, task.kind)
        elapsed = (perf_counter_ns() - started) / 1.0e6
    values = result.values
    if task == Task.TEMP:
        pred = np.clip(values, 16, 30)
    elif task.kind == Kind.REG:
        pred = np.clip(values, 0, 24 * 60)
    else:
        pred = values
    truth = history.data[task.value][future].astype(float)
    return {
        "task": task.value,
        "n": len(train),
        "model": model,
        "features": features,
        "active_features": result.columns,
        "fallback": result.fallback,
        "warning": "|".join(sorted({str(w.category.__name__) for w in events})),
        "train_days": train.tolist(),
        "test_days": future.tolist(),
        "train_mean": float(y.mean()),
        "train_sd": float(y.std()),
        "train_unique": len(np.unique(y)),
        "actual": truth.tolist(),
        "prediction": pred.tolist(),
        "clipped": int(np.sum(values != pred)),
        "latency_ms": elapsed,
        **scores(task, truth, pred),
    }
