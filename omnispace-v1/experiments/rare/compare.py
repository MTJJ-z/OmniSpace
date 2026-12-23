"""Locked selection and paired household intervals for the two-hour follow-up."""

from __future__ import annotations

import numpy as np

from .models import CANDIDATES

TOLERANCE = 0.00035
DRAWS = 2000


def average(values):
    known = [x for x in values if x is not None]
    return float(np.mean(known)) if known else None


def summarize(reports):
    result = {}
    for name in CANDIDATES:
        lines = [r[name] for r in reports]
        summary = {
            k: average(r[k] for r in lines) for k in ("brier", "ap", "auc", "ece", "predicted", "rate")
        }
        for key in ("half", "review", "raw_half"):
            fields = (
                "slots",
                "missed_evidence",
                "tp",
                "fp",
                "fn",
                "tn",
                "uninterrupted_hits",
                "reopened_hits",
            )
            counts = {k: sum(r[key][k] for r in lines) for k in fields}
            counts.update(
                {
                    k: average(r[key][k] for r in lines)
                    for k in ("precision", "recall", "fpr", "verified_per_slot")
                }
            )
            summary[key] = counts
        for k in ("known", "missing", "positives", "reopened", "uninterrupted"):
            summary[k] = sum(r[k] for r in lines)
        summary["raw_brier"] = average(r["raw"]["brier"] for r in lines)
        result[name] = summary
    return result


def choice(warm, cold):
    # The review slot remains purely analytical, never a notification policy.
    ranked = []
    for name in CANDIDATES:
        brier = average(group[name]["brier"] for group in (warm, cold))
        hits = average(group[name]["review"]["verified_per_slot"] for group in (warm, cold))
        ranked.append(dict(name=name, brier=brier, hits=hits))
    best = min(ranked, key=lambda x: x["brier"])
    for row in ranked:
        row["eligible"] = row["brier"] <= best["brier"] + TOLERANCE
    ranked.sort(key=lambda x: (not x["eligible"], -x["hits"], x["brier"], x["name"]))
    return dict(
        selected=ranked[0]["name"], lowest_brier=best["name"], ranked=ranked, tolerance=TOLERANCE
    )


def _statistics(vectors):
    return np.stack(
        [
            vectors[..., 0] / np.maximum(vectors[..., 1], 1),
            vectors[..., 3] / np.maximum(vectors[..., 2], 1),
            vectors[..., 3] / np.maximum(vectors[..., 5], 1),
        ],
        axis=-1,
    )


def intervals(panels, selected, seed=92171):
    """Paired two-stage bootstrap. Resample simulator cohorts and then whole homes."""
    n = len(panels)
    baseline_names = list(dict.fromkeys(["trees", "bins", "compact", "path", "mean", selected]))
    data = np.asarray([[panel[k] for k in baseline_names] for panel in panels], dtype=float)
    m = data.shape[2]
    target = baseline_names.index(selected)
    true = _statistics(data.sum(axis=2)).mean(axis=0)
    true -= true[target].copy()
    rng = np.random.default_rng(seed)
    groups = np.empty((DRAWS, len(baseline_names), 3))
    for i in range(0, DRAWS, 50):
        # Counts are common across candidates, for every bootstrap draw.
        accum = np.zeros((50, len(baseline_names), 3))
        choices = rng.integers(0, n, size=(n, 50))
        for subsample in choices:
            for cohort in range(n):
                ix = np.flatnonzero(subsample == cohort)
                weights = rng.multinomial(m, np.full(m, 1 / m), size=len(ix))
                totals = np.einsum("dm,cmk->dck", weights, data[cohort], optimize=True)
                accum[ix] += _statistics(totals) / n
        groups[i : i + 50] = accum - accum[:, target : target + 1]
    ci = np.quantile(groups, [0.025, 0.975], axis=0)
    return {
        name: {
            stat: dict(delta=float(-true[j, i]), low=float(-ci[1, j, i]), high=float(-ci[0, j, i]))
            for i, stat in enumerate(("brier", "verified_per_slot", "recall"))
        }
        for j, name in enumerate(baseline_names)
        if name != selected
    }
