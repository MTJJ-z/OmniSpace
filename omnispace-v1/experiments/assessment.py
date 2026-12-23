"""Paired retrospective scoring on a lock-defined collection of candidates."""

from __future__ import annotations

import numpy as np

from omni.series import INTENT, REGRESSION, TASKS

from .compare import cached, contrasts, directory, read_report, summaries
from .heads import forecasts, score
from .inference import Predictor
from .metrics import grouped
from .occlusion import evaluate_ablations
from .policies import evaluate_policies
from .seal import TEST, write_json
from .train import VALIDATION, open_model

FRACTION = 0.1


def quota(y, p, fraction=FRACTION):
    """Top fraction at a fixed review cost. Offline metric only. Ties split uniformly."""
    valid = np.isfinite(y)
    y, p = y[valid], p[valid]
    n = len(y)
    if n == 0:
        return {"n": 0}
    k = max(1, int(n * fraction))
    threshold = float(np.partition(p, n - k)[n - k])
    chosen = p > threshold
    tie = p == threshold
    probability = (k - int(chosen.sum())) / int(tie.sum())
    true = float(y[chosen].sum() + y[tie].sum() * probability)
    positives = int(y.sum())
    return {
        "n": n,
        "k": k,
        "positives": positives,
        "tp": true,
        "fp": k - true,
        "fn": positives - true,
        "tn": n - positives - (k - true),
        "precision": true / k,
        "recall": true / positives if positives else None,
        "boundary_ties": int(tie.sum()),
    }


def rank_metrics(data, prob):
    return {k: quota(data["y"][:, i], prob[:, i]) for i, k in enumerate(TASKS) if k not in REGRESSION}


def measure(root, models, parts, *, use_cache=False):
    forecasts = {}
    results = {}
    quota_scores = {}
    details = {}
    for name, recipe in models.items():
        forecasts[name] = {k: [] for k in parts}
        reports = []
        budgets = []
        mode = recipe["mode"]
        for seed in recipe["seeds"]:
            read_report(root, name, seed)
            evaluator = None if use_cache else Predictor(open_model(directory(root, name, seed)))
            entry = {mode: {}}
            budget = {}
            for part, data in parts.items():
                if use_cache:
                    if part not in VALIDATION:
                        raise PermissionError("验证缓存不能用于最终测试")
                    out = cached(root, name, seed, mode, part)
                else:
                    out = evaluator(data["x"], data["action"], mode)
                forecasts[name][part].append(out)
                if not use_cache:
                    entry[mode][part] = grouped(data, out, details=True)
                budget[part] = rank_metrics(data, out)
            reports.append({"seed": seed, "metrics": entry})
            budgets.append(budget)
        if not use_cache:
            results[name] = summaries(reports, mode, tuple(parts))
            details[name] = reports
        quota_scores[name] = budgets
    return forecasts, results, quota_scores, details


def final_scores(root, parts, lock):
    if tuple(parts) != TEST:
        raise ValueError("最终分区不完整")
    plan = lock["candidates"]
    projected, models, quotas, details = measure(root, plan, parts)
    best = lock["state"]
    pairings = contrasts(parts, projected, best)
    effects = evaluate_ablations(root, parts, plan, projected, best)
    intent = forecasts(root, parts)
    head_results = {
        k: [{part: score(data["y"], v[part]) for part, data in parts.items()} for v in runs]
        for k, runs in intent.items()
    }
    policies = evaluate_policies(root, parts)
    summary = {
        "selected": best,
        "scores": models,
        "contrasts": pairings,
        "heads": head_results,
        "method": lock["method"],
        "matched_inquiries": all(p["matched"] for p in policies.values()),
        "head_tasks": list(INTENT),
        "simulated": True,
        "splits": {p: len(d["x"]) for p, d in parts.items()},
    }
    folder = root / "evaluation"
    write_json(folder / "heads-and-policy.json", policies)
    write_json(folder / "ablation.json", effects)
    write_json(folder / "same-budget.json", quotas)
    write_json(folder / "details.json", details)
    write_json(folder / "results.json", summary)
    print(
        "Locked candidate",
        best,
        "state",
        round(models[best]["mean"], 6),
        "cross-home",
        round(models[best]["primary"]["test_unseen"]["mean"], 6),
        flush=True,
    )
    return summary
