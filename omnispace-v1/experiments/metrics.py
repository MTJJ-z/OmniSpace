"""Task-wise metrics with explicit denominators and a predeclared state objective."""

from __future__ import annotations

import numpy as np

from omni.series import FUTURE, INTENT, REGRESSION, TASKS, TYPICAL

STATE = TYPICAL + FUTURE
STATE_COUNT = len(STATE)


def mean(a):
    return float(np.mean(a)) if len(a) else None


def reliability(y, p):
    bins = np.minimum((p * 10).astype(np.int32), 9)
    return [
        {"n": int((bins == i).sum()), "p": mean(p[bins == i]), "frequency": mean(y[bins == i])}
        for i in range(10)
    ]


def task_score(y, p, continuous=False, *, details=False):
    mask = np.isfinite(y)
    result = {"n": int(mask.sum()), "missing": int((~mask).sum())}
    if not mask.any():
        return result | {"loss": None}
    y, p = y[mask].astype(float), p[mask].astype(float)
    if not np.isfinite(p).all() or np.any((p < 0) | (p > 1)):
        raise ValueError("非法预测")
    if continuous:
        loss = float(np.mean(np.abs(p - y)))
        return result | {"loss": loss, "mae_min": 120 * loss, "mean_min": 120 * float(y.mean())}
    predicted = p >= 0.5
    positive = y == 1
    bins = reliability(y, p)
    fp = predicted & ~positive
    fn = (~predicted) & positive
    brier = float(np.mean((y - p) ** 2))
    safe = p.clip(1e-6, 1 - 1e-6)
    result.update(
        loss=brier,
        brier=brier,
        nll=float(-np.mean(y * np.log(safe) + (1 - y) * np.log(1 - safe))),
        prevalence=float(positive.mean()),
        avg_probability=float(p.mean()),
        accuracy=float(np.mean(positive == predicted)),
        tp=int((positive & predicted).sum()),
        tn=int((~positive & ~predicted).sum()),
        fp=int(fp.sum()),
        fn=int(fn.sum()),
        fpr=mean(fp[~positive]),
        fnr=mean(fn[positive]),
        ece=float(sum(r["n"] * abs(r["p"] - r["frequency"]) for r in bins if r["n"]) / len(y)),
    )
    if details:
        result["bins"] = bins
    return result


def evaluate(y, prob, *, details=False):
    if y.shape != prob.shape or y.shape[1] != len(TASKS):
        raise ValueError("任务维数不一致")
    tasks = {
        name: task_score(y[:, i], prob[:, i], name in REGRESSION, details=details)
        for i, name in enumerate(TASKS)
    }

    def macro(names):
        return mean([tasks[k]["loss"] for k in names if tasks[k]["loss"] is not None])

    return {"state": macro(STATE), "intent": macro(INTENT), "tasks": tasks}


def grouped(data, prob, details=False):
    cuts = {
        "all": np.ones(len(prob), bool),
        "rare": data["rare"] == 1,
        "offline": data["gap"] == 1,
        "replaced": data["swapped"] == 1,
        "winter": data["winter"] == 1,
        "guests": data["guest"] == 1,
        "first_night": data["day"] == data["day"].min(),
        "silent": data["action"] == 0,
        "reminded": data["action"] == 1,
        "heating_only": data["action"] == 2,
    }
    return {
        k: evaluate(data["y"][m], prob[m], details=details and k == "all") | {"n": int(m.sum())}
        for k, m in cuts.items()
    }


def error_by_home(data, predictions):
    """Sum losses within a household. Average seed scores before resampling households."""
    homes, index = np.unique(data["home"], return_inverse=True)
    y = data["y"][:, :STATE_COUNT]
    available = np.isfinite(y)
    error = np.abs(np.array(predictions)[:, :, :STATE_COUNT] - np.nan_to_num(y)[None, ...])
    for i, name in enumerate(STATE):
        if name not in REGRESSION:
            error[:, :, i] **= 2
    losses = error.mean(axis=0) * available
    numerator = np.zeros((len(homes), STATE_COUNT))
    counts = np.zeros_like(numerator)
    np.add.at(numerator, index, losses)
    np.add.at(counts, index, available)
    return numerator, counts


def paired_delta(data, a, b, n=1000, seed=9):
    sa, c = error_by_home(data, a)
    sb, _ = error_by_home(data, b)
    rng = np.random.default_rng(seed)
    counts = rng.multinomial(len(c), [1 / len(c)] * len(c), n)
    cnt = counts @ c
    delta = np.nanmean(
        np.divide(counts @ (sa - sb), cnt, out=np.full_like(cnt, np.nan), where=cnt > 0), axis=1
    )
    return {
        "mean": float(np.mean((sa - sb).sum(axis=0) / np.maximum(c.sum(axis=0), 1))),
        "p025": float(np.quantile(delta, 0.025)),
        "p975": float(np.quantile(delta, 0.975)),
        "homes": len(c),
        "resamples": n,
    }
