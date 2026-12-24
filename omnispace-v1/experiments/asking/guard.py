"""Conservative fallback based only on earlier, single-action, randomized logs."""

from __future__ import annotations

import numpy as np

from omni.ask_runtime import CANDIDATES, SLOTS

from .models import Logged
from .policy import replay

BASE = "first"
# Uniform supplies the randomized baseline. Using the logging action as that
# policy's random seed would give it spurious 100% agreement with the log.
SELECTABLE = tuple(k for k in CANDIDATES if k != "uniform")
Z = 1.645
MAX_COMPLAINT_RISE = 0.01
MIN_MATCHES = 150


def paired(values, home):
    unique, map_to = np.unique(home, return_inverse=True)
    counts = np.bincount(map_to)
    if len(unique) < 2 or np.any(counts != 2):
        raise ValueError("每个合成家庭须有两名成员")
    cluster = np.bincount(map_to, weights=values) / counts
    mu = float(cluster.mean())
    se = float(cluster.std(ddof=1) / np.sqrt(len(cluster)))
    return dict(delta=mu, se=se, lower=mu - Z * se, upper=mu + Z * se)


def audit(panel, answers, models):
    logged = Logged.join(panel, answers)
    when = panel.randomized
    if not np.array_equal(panel.gate == 0, np.arange(len(SLOTS)) <= when[:, None]):
        raise ValueError("复核不能使用询问之后的行为")
    plan = replay(panel, models)
    report = {}
    base_matches = (plan.chosen(BASE) == when).astype(int)
    for arm in SELECTABLE:
        matches = (plan.chosen(arm) == when).astype(int)
        # Known logging propensity = 1/3. Nonmatches contribute exactly zero.
        weight = len(SLOTS) * (matches - base_matches)
        gain = paired(weight * logged.event, panel.home)
        complaint = paired(weight * (logged.complaint == 1), panel.home)
        enough = min(matches.sum(), base_matches.sum()) >= MIN_MATCHES
        use = bool(enough and gain["lower"] > 0 and complaint["delta"] <= MAX_COMPLAINT_RISE)
        report[arm] = dict(
            contacts=len(when),
            matches=int(matches.sum()),
            base_matches=int(base_matches.sum()),
            yield_difference=gain,
            complaints=complaint,
            selected=arm if use else BASE,
        )
    return report


def prior(part, *, sudden=False):
    """Map the synthetic scenario to its *past* log, never its test labels."""
    phase, kind = part.split("_", 1)
    if sudden and kind != "reversal":
        raise ValueError("只有原本表现正常、后来逆转的场景有这个对照")
    key = kind if kind in ("null", "reversal") and not sudden else "base"
    return f"{phase}_log_{key}"
