"""Separate known-outcome accuracy, charged review slots and missing evidence."""

from __future__ import annotations

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from .stopping import select


def ratio(a, b):
    return float(a / b) if b > 0 else None


def counts(take, y, reopen):
    known = np.isfinite(y)
    tp = int(np.sum(take & (y == 1)))
    fp = int(np.sum(take & (y == 0)))
    fn = int(np.sum(~take & (y == 1)))
    tn = int(np.sum(~take & (y == 0)))
    slots = int(take.sum())
    return dict(
        slots=slots,
        missed_evidence=int((~known & take).sum()),
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        reopened_hits=int(np.sum(take & (y == 1) & (reopen == 1))),
        uninterrupted_hits=int(np.sum(take & (y == 1) & (reopen == 0))),
        recall=ratio(tp, tp + fn),
        precision=ratio(tp, tp + fp),
        fpr=ratio(fp, fp + tn),
        verified_per_slot=ratio(tp, slots),
    )


def probability(scores, labels):
    if not np.all(np.isfinite(scores) & (scores >= 0) & (scores <= 1)):
        raise ValueError("概率无效")
    valid = np.isfinite(labels)
    p = scores[valid]
    y = labels[valid]
    both = len(y) > 0 and np.ptp(y) > 0
    bins = np.minimum((p * 10).astype(int), 9)
    ece = 0.0
    for idx in range(10):
        mask = bins == idx
        ece += abs(float((p[mask] - y[mask]).sum()))
    return dict(
        known=len(y),
        positives=int(y.sum()),
        missing=int((~valid).sum()),
        brier=ratio(((p - y) ** 2).sum(), len(y)),
        ece=ratio(ece, len(y)),
        predicted=ratio(p.sum(), len(y)),
        rate=ratio(y.sum(), len(y)),
        ap=float(average_precision_score(y, p)) if both else None,
        auc=float(roc_auc_score(y, p)) if both else None,
    )


def score(p, raw, labels, home, day, prices):
    y, reopen = labels.T
    selected = select(p, home, day, prices)
    row = probability(p, y)
    row.update(
        reopened=int(((y == 1) & (reopen == 1)).sum()),
        uninterrupted=int(((y == 1) & (reopen == 0)).sum()),
        half=counts(p >= 0.5, y, reopen),
        review=counts(selected, y, reopen),
        raw=probability(raw, y),
        raw_half=counts(raw >= 0.5, y, reopen),
        score_min=float(p.min()),
        score_max=float(p.max()),
    )
    # The same order of anonymized household clusters is used for every model.
    _, index = np.unique(home, return_inverse=True)

    def by_home(values):
        return np.bincount(index, weights=values)

    contributions = np.column_stack(
        [
            by_home(np.nan_to_num((p - y) ** 2)),
            by_home(np.isfinite(y)),
            by_home(selected),
            by_home(selected & (y == 1)),
            by_home(selected & (y == 0)),
            by_home(y == 1),
        ]
    )
    return row, contributions
