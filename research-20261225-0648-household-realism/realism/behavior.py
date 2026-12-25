"""Chronological diagnostics on a single home. No imports from either world."""

import numpy as np
from homelearn.contracts import DAY, STEP_MIN

from .datasets import PROTOCOL

WIDTH = PROTOCOL["streak"]["days"]
LIMIT = PROTOCOL["streak"]["follow_days"]
FUTURE = PROTOCOL["future"]
FIELDS = (
    "day",
    "tick",
    "start_ready",
    "indoor",
    "start",
    "mode",
    "setpoint",
    "eligibility",
    "label_status",
)


def windows(x):
    """Aligned masks indexed by the *end* day of each run, with no calendar gaps."""
    day, y, mode, target = (x[k] for k in ("day", "start", "mode", "setpoint"))
    if not np.array_equal(day, np.arange(len(day))) or len(day) < WIDTH:
        raise ValueError("require full consecutive days, including missing opportunities")

    def all_true(values):
        return np.convolve(values.astype(int), np.ones(WIDTH, int), "full")[: len(day)] == WIDTH

    known = all_true(np.isfinite(y))
    on = all_true(y == 1)
    same = on & (all_true(mode == 0) | all_true(mode == 1))
    settings = np.lib.stride_tricks.sliding_window_view(target, WIDTH)
    spread = np.r_[np.full(WIDTH - 1, np.nan), np.ptp(settings, axis=1)]
    return {
        "valid5": known,
        "off5": all_true(y == 0),
        "start5": on,
        "mode5": same,
        "range1_5": same & (spread <= 1),
        "exact5": same & (spread == 0),
    }


def counts(x):
    y = x["start"]
    valid = np.isfinite(y)
    results = {k: int(m.sum()) for k, m in windows(x).items()}
    results.update(
        days=len(y),
        windows=len(y) - WIDTH + 1,
        valid=int(valid.sum()),
        starts=int((y == 1).sum()),
        settings=int(np.isfinite(x["setpoint"]).sum()),
        heat=int((x["mode"] == 1).sum()),
        no_start=int((y == 0).sum()),
        not_live=int((x["tick"] < 0).sum()),
    )
    results["fifteen"] = int(results["settings"] >= 15)
    results["unscored"] = int(((x["eligibility"] == "eligible") & ~valid).sum())
    results["compressed5"] = 0
    if valid.sum() >= WIDTH:
        compressed = {k: v[valid] for k, v in x.items()}
        compressed["day"] = np.arange(valid.sum())
        results["compressed5"] = int(windows(compressed)["mode5"].sum())
    return results


def similar(x, i, j):
    """Use pre-decision temperature and local time. No mode or outcome matching."""
    return (np.abs(x["indoor"][i] - x["indoor"][j]) <= FUTURE["temperature_radius"]) & (
        np.abs(x["tick"][i] % DAY - x["tick"][j] % DAY) * STEP_MIN <= FUTURE["minutes_radius"]
    )


def score(x, i, yhat, mode, target):
    y = x["start"][i]
    if not np.isfinite(y):
        return {"missing": 1}
    result = {"n": 1, "starts": int(y), "brier": float((yhat - y) ** 2)}
    result["recommend"] = int(yhat >= 0.5)
    result["wrong_start"] = int(yhat >= 0.5 and y == 0)
    result["hit"] = 0
    if y and np.isfinite(mode):
        correct = x["mode"][i] == mode
        result.update(modes=1, correct=int(correct))
        if correct and np.isfinite(target) and np.isfinite(x["setpoint"][i]):
            error = abs(float(x["setpoint"][i]) - target)
            result.update(temps=1, error=error, hit=int(yhat >= 0.5 and error <= 1))
    return result


def after_streak(x, name):
    """First streak per home, then first eligible match, including unscorable matches."""
    ends = np.flatnonzero(windows(x)[name])
    if not len(ends):
        return {}
    i = ends[0]
    a = np.arange(i - WIDTH + 1, i + 1)
    future = np.arange(i + 1, min(len(x["day"]), i + 1 + LIMIT))
    live = (x["eligibility"][future] == "eligible") & similar(x, i, future)
    matches = future[live]
    if not len(matches):
        return {"qualified": 1}
    j = matches[0]
    if np.any(x["start_ready"][a] < 0) or np.any(x["start_ready"][a] >= x["tick"][j]):
        raise ValueError("future labels in history")
    return {
        "qualified": 1,
        "matched": 1,
        "wait": int(j - i),
        **score(x, j, 1.0, x["mode"][i], float(np.median(x["setpoint"][a]))),
    }


def rolling(x):
    """Replay after the time cut, using only the last five known, context-matched decisions."""
    acc = {}
    eligible = x["eligibility"] == "eligible"
    for i in np.flatnonzero(eligible & (x["day"] >= FUTURE["first_day"])):
        acc["eligible"] = acc.get("eligible", 0) + 1
        ix = np.arange(max(0, i - FUTURE["max_history_days"]), i)
        ready = x["start_ready"][ix]
        keep = (ready >= 0) & (ready < x["tick"][i]) & similar(x, ix, i)
        hist = ix[keep][-WIDTH:]
        if len(hist) < WIDTH:
            continue
        starts = hist[x["start"][hist] == 1]
        mode, target = np.nan, np.nan
        if len(starts):
            # Match the most recent mode in an exact tie.
            heat = x["mode"][starts].mean()
            mode = x["mode"][starts[-1]] if heat == 0.5 else int(heat > 0.5)
            values = x["setpoint"][starts[x["mode"][starts] == mode]]
            if np.isfinite(values).any():
                target = float(np.floor(np.nanmedian(values) + 0.5))
        parts = score(x, i, len(starts) / WIDTH, mode, target)
        for k, v in parts.items():
            acc[k] = acc.get(k, 0) + v
    return acc


def stability(x):
    """Post-hoc same-P1 pair statistics. Include at most one nearest older match per lag bin."""
    starts = np.flatnonzero(np.isfinite(x["setpoint"]))
    i, j = np.triu_indices(len(starts), k=1)
    a, b = starts[i], starts[j]
    compare = similar(x, a, b) & (x["mode"][a] == x["mode"][b])
    result = {}
    for name, lo, hi in [("week", 1, 7), ("month", 8, 30), ("quarter", 31, 90), ("long", 91, 364)]:
        ii = np.flatnonzero(compare & (b - a >= lo) & (b - a <= hi))
        _, rev = np.unique(b[ii[::-1]], return_index=True)
        keep = ii[::-1][rev]
        error = np.abs(x["setpoint"][a[keep]] - x["setpoint"][b[keep]])
        result[name] = {
            "pairs": len(keep),
            "exact": int((error == 0).sum()),
            "error": float(error.sum()),
        }
    return result
