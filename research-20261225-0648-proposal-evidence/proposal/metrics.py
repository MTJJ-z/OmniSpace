"""All denominators are derived from a one-row-per-home table, including abstentions."""

import numpy as np

from .policy import CAP, METHODS, NEXT


def ratio(a, b):
    return a / b if b else np.nan


def calibration(p, h, n):
    bins = np.minimum(np.floor(p * 10), 9).astype(int)
    records = []
    for bucket in np.unique(bins):
        mask = bins == bucket
        total = n[mask].sum()
        if total:
            records.append(
                dict(
                    lo=bucket / 10,
                    n=total,
                    hit=h[mask].sum(),
                    predicted=p[mask] @ n[mask] / total,
                    observed=h[mask].sum() / total,
                )
            )
    return records


def summary(data, window):
    total = len(data)
    asked = data[data.day.notna()]
    n = asked.n.sum()
    scored = asked[asked.n > 0]
    six = asked[asked.n == NEXT]
    asked_count = len(asked)
    h, p, lengths = (asked[k].to_numpy() for k in ("hit", "score", "n"))
    bins = calibration(p, h, lengths)
    err = sum(b["n"] * abs(b["predicted"] - b["observed"]) for b in bins)
    capped = data.day.fillna(window + 1)
    return dict(
        homes=total,
        offers=asked_count,
        day=asked.day.median(),
        wait=capped.mean(),
        d5=(capped <= min(5, window)).sum(),
        d15=(capped <= min(15, window)).sum(),
        d30=(capped <= min(30, window)).sum(),
        manual_lt15=(asked.manual < 15).sum(),
        conditioned=(asked.condition.fillna("") != "").sum(),
        scored=len(scored),
        six=len(six),
        bad6=(six.hit < 4).sum(),
        first_miss=(asked["first"] == 0).sum(),
        n=n,
        hit=h.sum(),
        rate=ratio(h.sum(), n),
        start=ratio(asked.starts.sum(), asked.starts.sum() + asked.quiet.sum()),
        quiet=asked.quiet.sum(),
        unknown=asked.unknown.sum(),
        mode=ratio(asked.correct.sum(), asked.modes.sum()),
        mae=ratio(asked.mae.sum(), n - asked.quiet.sum()),
        exact=ratio(asked.exact.sum(), n - asked.quiet.sum()),
        mean_p=ratio(p @ lengths, n),
        brier=ratio(((1 - p) ** 2 @ h + (p**2) @ (lengths - h)), n),
        ece=ratio(err, n),
        demand=data.demand.sum(),
        hits60=asked.follow_hits.sum(),
        triggers60=asked.follow_triggers.sum(),
        coverage=ratio(asked.follow_hits.sum(), data.demand.sum()),
    ), bins


def budget(data):
    # Preserve chronological order. No outcome or score is used to fill the quota.
    cutoff = int(len(data) * CAP)
    out = data.sort_values(["day", "home"]).copy()
    out.loc[out.index[cutoff:], "day"] = np.nan
    out.loc[out.day.isna(), ["follow_hits", "follow_triggers"]] = 0
    return out.sort_values("home")


def paired(frames, window, reps=2000):
    size = len(frames["legacy15"])
    draws = np.random.default_rng(251225).integers(size, size=(reps, size))
    stats = {}
    for key, group in frames.items():
        g = group.sort_values("home")

        def total(k):
            v = k.fillna(0).to_numpy()
            return np.r_[v.sum(), v[draws].sum(axis=1)]

        with np.errstate(invalid="ignore", divide="ignore"):
            stats[key] = dict(
                rate=total(g.hit) / total(g.n),
                coverage=total(g.follow_hits) / total(g.demand),
                wait=total(g.day.fillna(window + 1)) / size,
                offers=total(g.day.notna()) / size,
                d30=total(g.day <= min(30, window)) / size,
                quiet=total(g.quiet) / total(g.n),
            )
    for method, ref in (
        ("logit", "legacy15"),
        ("logit", "beta"),
        ("context", "logit"),
        ("separate", "logit"),
        ("discount", "beta"),
    ):
        for metric, vals in stats[method].items():
            delta = vals - stats[ref][metric]
            draws_ok = delta[1:][np.isfinite(delta[1:])]
            lo, hi = np.quantile(draws_ok, [0.025, 0.975]) if len(draws_ok) else (np.nan, np.nan)
            yield dict(
                method=method,
                ref=ref,
                metric=metric,
                delta=delta[0],
                lo=lo,
                hi=hi,
                finite=len(draws_ok),
            )


def tables(data, window):
    results, bins, pairs, fast = [], [], [], []
    for tag, rows in data.groupby("origin"):
        frames = {method: rows[rows.method == method] for method in METHODS}
        if not all(list(g.home) == list(frames["legacy15"].home) for g in frames.values()):
            raise ValueError("missing homes")
        for scenario in ("one", "cap"):
            selections = frames if scenario == "one" else {m: budget(g) for m, g in frames.items()}
            for method, group in selections.items():
                head = dict(origin=tag, budget=scenario, method=method)
                details, prob = summary(group, window)
                results.append(dict(**head, **details))
                bins.extend(dict(**head, **b) for b in prob)
                if scenario == "one":
                    for part, mask in (
                        ("day1_5", group.day <= 5),
                        ("early", group.manual < 15),
                        ("other", group.manual >= 15),
                        ("condition", group.condition.fillna("") != ""),
                    ):
                        if mask.any():
                            segment, _ = summary(group[mask], window)
                            fast.append(dict(**head, group=part, **segment))
            if scenario == "one":
                pairs.extend(dict(origin=tag, **p) for p in paired(frames, window))
    return {"summary": results, "calibration": bins, "pairs": pairs, "segments": fast}
