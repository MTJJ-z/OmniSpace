"""Falsification test on paired, observationally identical homes with opposite goals."""

from __future__ import annotations

import json
import platform
import sys
from dataclasses import replace
from pathlib import Path
from time import perf_counter

import numpy as np
import sklearn
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from omni.memory import DAY, Scope, answer, ask, empty_memory, lookup, revoke, save

SEEDS = (37, 157, 773, 1187, 2909)
N_TRAIN = 3200
N_PAIRS = 384


def synthetic_inputs(rng, n):
    """Seven prior nights, then only the visible, pre-decision fields on night eight."""
    trait = rng.normal(size=(n, 1))
    season = rng.normal(size=(n, 1))
    late = trait * 0.67 + rng.normal(size=(n, 8))
    temp = 22 + season * 2 + rng.normal(size=(n, 8))
    minutes = np.maximum(0, 12 + trait * 4 + rng.normal(0, 7, size=(n, 8)))
    busy = rng.random((n, 8)) < 0.14
    hot = rng.random((n, 8)) < 1 / (1 + np.exp(-0.28 * (24 - temp) - 0.25 * late))
    handoff = (rng.random((n, 7)) < 0.13) & hot[:, :7]
    turns = (rng.random((n, 7)) < 0.79) & hot[:, :7] & ~handoff
    gaps = rng.random((n, 7)) < 0.09
    time_to_off = np.clip(26 + trait * 8 + rng.normal(0, 12, (n, 7)), 2, 119)
    observed = np.stack([late, temp, minutes, busy, hot], axis=2)
    history = np.concatenate(
        [
            observed[:, :7],
            np.stack(
                [turns & ~gaps, handoff & ~gaps, np.where(turns & ~gaps, time_to_off, 0), ~gaps], axis=2
            ),
        ],
        axis=2,
    )
    snapshot = observed[:, 7].copy()
    snapshot[:, 4] = 1  # Everyone is looking at the same "heating still on" question.
    return history, snapshot, trait[:, 0]


def cohort(seed):
    train_rng, test_rng, pair_rng, order_rng = [
        np.random.default_rng(x) for x in np.random.SeedSequence(seed).spawn(4)
    ]

    def ordinary(rng, n):
        history, snapshot, bias = synthetic_inputs(rng, n)
        p = 1 / (
            1 + np.exp(-(-0.8 * bias + 0.28 * (snapshot[:, 1] - 22) - 0.64 * snapshot[:, 3] + 0.15))
        )
        goal = (rng.random(n) < p).astype(int)
        answered = rng.random(n) < 0.60
        return history, snapshot, goal, answered

    h, s, y, known = ordinary(train_rng, N_TRAIN)
    test = ordinary(test_rng, N_PAIRS * 2)
    pair_h, pair_s, _ = synthetic_inputs(pair_rng, N_PAIRS)
    order = order_rng.permutation(2 * N_PAIRS)
    # The world emits the earlier answer stream and the private scoring labels.
    # Only the scorer sees the evaluation target and the pair indices.
    prior = pair_rng.integers(0, 2, size=N_PAIRS)
    intent = np.column_stack((prior, 1 - prior)).reshape(-1)
    responds = np.random.default_rng(seed + 783).random(N_PAIRS) < 0.64
    replies = [
        (("remind10", "keep15") if intent[k] else ("keep15", "remind10"))
        if responds[k // 2]
        else (None, None)
        for k in order
    ]
    twins = (
        pair_h.repeat(2, axis=0)[order],
        pair_s.repeat(2, axis=0)[order],
        intent[order],
        np.argsort(order),
    )
    return (h[known], s[known], y[known]), test, twins, replies


def inputs(history, snapshot, full):
    if not full:
        return snapshot
    return np.concatenate([snapshot, history.reshape(len(history), -1)], axis=1)


def metrics(prob, labels):
    decisions = (prob >= 0.5).astype(int)
    return {
        "n": len(labels),
        "accuracy": float(np.mean(decisions == labels)),
        "brier": float(np.mean((prob - labels) ** 2)),
        "fp": int(((decisions == 1) & (labels == 0)).sum()),
        "fn": int(((decisions == 0) & (labels == 1)).sum()),
    }


def paired_score(prob, labels, inverse):
    pairs = prob[inverse].reshape(-1, 2)
    y = labels[inverse].reshape(-1, 2)
    assert np.all(y[:, 0] + y[:, 1] == 1)
    assert np.allclose(pairs[:, 0], pairs[:, 1], atol=1e-10, rtol=0)
    score = metrics(prob, labels)
    assert score["accuracy"] == 0.5 and score["brier"] >= 0.25 - 1e-12
    predicted = 0.25 + float(np.mean((pairs[:, 0] - 0.5) ** 2))
    assert abs(predicted - score["brier"]) < 1e-10
    return score | {"max_pair_delta": float(np.max(abs(pairs[:, 0] - pairs[:, 1])))}


def models(seed):
    return [
        ("constant", False, None),
        ("snapshot_logit", False, make_pipeline(StandardScaler(), LogisticRegression(max_iter=300))),
        ("history_logit", True, make_pipeline(StandardScaler(), LogisticRegression(max_iter=300))),
        (
            "history_trees",
            True,
            ExtraTreesClassifier(
                n_estimators=64, min_samples_leaf=10, max_features=0.55, random_state=seed, n_jobs=1
            ),
        ),
        (
            "history_mlp",
            True,
            make_pipeline(
                StandardScaler(),
                MLPClassifier(
                    hidden_layer_sizes=(32, 16),
                    random_state=seed,
                    early_stopping=True,
                    max_iter=100,
                    validation_fraction=0.2,
                ),
            ),
        ),
    ]


def fit_no_memory(train, test, twins, seed):
    h, s, y = train
    ph, ps, labels, inverse = twins
    pairs = inputs(ph, ps, True)[inverse].reshape(N_PAIRS, 2, -1)
    assert np.array_equal(pairs[:, 0], pairs[:, 1])
    out = {}
    for name, full, model in models(seed):
        start = perf_counter()
        if model is not None:
            model.fit(inputs(h, s, full), y)
        train_ms = (perf_counter() - start) * 1000

        def predict(hist, snap, algorithm=model, include_history=full):
            if algorithm is None:
                return np.full(len(snap), 0.5)
            return algorithm.predict_proba(inputs(hist, snap, include_history))[:, 1]

        ordinary = metrics(predict(test[0], test[1]), test[2])
        paired = paired_score(predict(ph, ps), labels, inverse)
        out[name] = {
            "training_answers": len(y),
            "fit_ms": train_ms,
            "ordinary": ordinary,
            "paired": paired,
        }
    return out


def memory_predictions(replies):
    """This policy receives authorized, time-stamped answers, not outcome labels."""
    n = len(replies)
    predictions = {
        k: np.full(n, 0.5)
        for k in (
            "silent",
            "undelivered",
            "before_reply",
            "after_reply",
            "no_memory",
            "new_member",
            "new_binding",
            "revoke",
            "shift_unreported",
            "shift_confirmed",
        )
    }
    for i, (label, changed) in enumerate(replies):
        scope = Scope("lab", "U")
        m = empty_memory()
        q = ask(m, scope, 3600, "week-1")

        def p(who, when, mm=m):
            item = lookup(mm, who, when)
            return 0.5 if item is None else 0.95 if item["goal"] == "off_after_bath" else 0.05

        predictions["silent"][i] = p(scope, 3 * DAY)
        failure = empty_memory()
        ask(failure, scope, 3600, "week-1", delivery="failed")
        predictions["undelivered"][i] = p(scope, 3 * DAY, failure)
        if label is not None:
            answer(m, scope, DAY + 3600, q, label, explicit=True)
        predictions["before_reply"][i] = p(scope, DAY)
        predictions["after_reply"][i] = p(scope, 2 * DAY)
        predictions["no_memory"][i] = p(scope, 2 * DAY, empty_memory())
        predictions["new_member"][i] = p(replace(scope, member="V"), 2 * DAY)
        predictions["new_binding"][i] = p(replace(scope, version=2), 2 * DAY)
        predictions["shift_unreported"][i] = p(scope, 3 * DAY)
        if label is not None:
            save(m, scope, 3 * DAY + 1, changed, explicit=True)
        predictions["shift_confirmed"][i] = p(scope, 4 * DAY)
        revoke(m, scope, 4 * DAY + 1)
        predictions["revoke"][i] = p(scope, 5 * DAY)
    return predictions


def memory_scores(predictions, current, answered):
    rows = {}
    for case, prob in predictions.items():
        truth = 1 - current if case.startswith("shift") else current
        mask = prob != 0.5
        rows[case] = metrics(prob, truth) | {
            "explicit_answers": int(mask.sum()),
            "coverage": float(mask.mean()),
            "accuracy_answered": float(np.mean((prob[mask] > 0.5) == truth[mask]))
            if mask.any()
            else None,
        }
        if case in {
            "silent",
            "undelivered",
            "no_memory",
            "before_reply",
            "new_member",
            "new_binding",
            "revoke",
        }:
            assert not mask.any() and rows[case]["accuracy"] == 0.5
        else:
            assert int(mask.sum()) == answered
    return rows


def run_twins():
    results = []
    with threadpool_limits(limits=1):
        for seed in SEEDS:
            train, test, paired, replies = cohort(seed)
            results.append(
                {
                    "seed": seed,
                    "no_memory": fit_no_memory(train, test, paired, seed),
                    "memory": memory_scores(
                        memory_predictions(replies),
                        paired[2],
                        sum(first is not None for first, _ in replies),
                    ),
                }
            )
    return {
        "experiment": "twins-v1",
        "synthetic": True,
        "seeds": list(SEEDS),
        "pairs_per_seed": N_PAIRS,
        "python": platform.python_version(),
        "sklearn": sklearn.__version__,
        "numpy": np.__version__,
        "colab_module_loaded": "google.colab" in sys.modules,
        "results": results,
    }


def summarize(report):
    summary = {}
    for key in report["results"][0]["no_memory"]:
        rows = [s["no_memory"][key] for s in report["results"]]
        summary[key] = {
            metric: float(np.mean([r[group][name] for r in rows]))
            for metric, group, name in [
                ("ordinary_accuracy", "ordinary", "accuracy"),
                ("twin_accuracy", "paired", "accuracy"),
                ("twin_brier", "paired", "brier"),
            ]
        }
    for key in report["results"][0]["memory"]:
        rows = [s["memory"][key] for s in report["results"]]
        summary[key] = {
            name: float(np.mean([r[name] for r in rows])) for name in ("accuracy", "brier", "coverage")
        }
    return summary


if __name__ == "__main__":
    report = run_twins()
    out = Path("runs/twins.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf8")
    print(json.dumps(summarize(report), indent=2))
