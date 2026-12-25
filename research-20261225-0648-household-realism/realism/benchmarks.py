"""External distances with paired home resampling. Intervals condition on the published summaries."""

from functools import cache

import numpy as np
import pandas as pd

from .datasets import PROTOCOL
from .hourly import REFERENCE


@cache
def weights(n):
    config = PROTOCOL["bootstrap"]
    rng = np.random.default_rng(config["seed"])
    w = rng.multinomial(n, np.ones(n) / n, size=config["replicates"])
    return np.vstack([np.ones(n), w])


def grouped(frame):
    versions = [frame[frame.variant == v].sort_values("home") for v in ("original", "revised")]
    if not np.array_equal(versions[0].home.to_numpy(), versions[1].home.to_numpy()):
        raise ValueError("unpaired samples")
    return versions


def contrast(key, reference, pair, n, unit, source, bound=False):
    def error(array):
        return (reference - array).clip(0) if bound else np.abs(array - reference)

    orig, revised = pair
    a, b = error(orig), error(revised)
    delta = b - a
    lo, hi = np.quantile(delta[1:], [0.025, 0.975])
    return {
        "metric": key,
        "source": source,
        "unit": unit,
        "homes": n,
        "reference": reference,
        "type": "floor" if bound else "point",
        "original": orig[0],
        "revised": revised[0],
        "original_error": a[0],
        "revised_error": b[0],
        "error_delta": delta[0],
        "lo": lo,
        "hi": hi,
    }


def population(calendar, monthly):
    tables = grouped(calendar)
    n = len(tables[0])
    w = weights(n)
    rows = []
    for name, ref, unit, source, function in [
        ("runtime_le_2.53_days", 15.67, "%", "Buildings §3.1", lambda x: 100 * (x.hours <= 24 * 2.53)),
        (
            "runtime_ge_105.19_days",
            12.24,
            "%",
            "Buildings §3.2 / T2",
            lambda x: 100 * (x.hours >= 24 * 105.19),
        ),
        ("sjl_negative", 31.53, "%", "JMIR", lambda x: 100 * (x.sjl < 0)),
        ("sjl_over_60", 17.07, "%", "JMIR", lambda x: 100 * (x.sjl > 60)),
        ("winter_c", 12.7, "C", "Lin", lambda x: x.winter_c),
        ("winter_heat_h", 1.4, "h/day", "Lin", lambda x: x.winter_heat_h),
    ]:
        pair = [w @ function(x).to_numpy() / n for x in tables]
        rows.append(contrast(name, ref, pair, n, unit, source))
    for unit in ["starts", "ticks"]:
        pair = [100 * (w @ x["band_" + unit]) / (w @ x["cool_" + unit]) for x in tables]
        rows.append(contrast("summer_24_28_" + unit, 85, pair, n, "%", "E&B Fig3", bound=True))
    for site, summer, winter in [
        ("57516", [25.8, 29.7], [8.8, 10.4]),
        ("58362", [27.3, 30], [17, 19.1]),
    ]:
        for season, months, reference in [("summer", [6, 7, 8], summer), ("winter", [12, 1, 2], winter)]:
            subset = monthly[(monthly.station == site) & monthly.month.isin(months)]
            views = [x.pivot(index="home", columns="month", values="bedroom_c") for x in grouped(subset)]
            size = len(views[0])
            means = [weights(size) @ x.to_numpy() / size for x in views]
            for label, op, value in zip(("low", "high"), (np.min, np.max), reference, strict=True):
                pair = [op(a, axis=1) for a in means]
                rows.append(contrast(f"{site}_{season}_{label}", value, pair, size, "C", "Qi §3.2.1"))
    return rows


def hours(hourly):
    rows, series = [], []
    for mode, target in REFERENCE.items():
        ref = np.asarray(target)
        groups = grouped(hourly[hourly["mode"] == mode])
        n = groups[0].home.nunique()

        def pool(x, field, n=n):
            return weights(n) @ x.pivot(index="home", columns="hour", values=field).to_numpy()

        profiles = {}
        for field in ("days", "active"):
            rates = [100 * pool(x, "ticks") / pool(x, field) / 6 for x in groups]
            profiles[field] = rates
            error = [np.abs(x - ref).mean(axis=1) for x in rates]
            rows.append(contrast(mode + "_mae_" + field, 0, error, n, "pp", "Chen T1"))
        distance = [
            0.5 * np.abs(x / x.sum(axis=1, keepdims=True) - ref / ref.sum()).sum(axis=1)
            for x in profiles["days"]
        ]
        rows.append(contrast(mode + "_shape_tv", 0, distance, n, "TV", "Chen T1"))
        for h, value in enumerate(target):
            item = {"mode": mode, "hour": h, "reference_pct": value}
            for j, variant in enumerate(("original", "revised")):
                item[variant + "_pct"] = profiles["days"][j][0, h]
                item[variant + "_active_pct"] = profiles["active"][j][0, h]
            series.append(item)
    return rows, pd.DataFrame(series)
