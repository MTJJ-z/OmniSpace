"""Reduce paired trajectories to separately auditable, per-house sufficient statistics."""

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from homelearn.runtime import read, save, signature
from homelearn.storage import intact, inventory

from .behavior import FIELDS, after_streak, counts, rolling, stability, windows
from .datasets import RUNS, YEAR, evaluation
from .evaluate import BASE, identity
from .world import VARIANTS

REDUCED = RUNS / "by_home"
MAIN = ("original", "revised")


def decision_columns(path):
    return {
        c: col.to_numpy()
        for c, col in zip(
            FIELDS, pq.read_table(path, columns=list(FIELDS), use_threads=False).columns, strict=True
        )
    }


def calendar_stats(days):
    nights = days[days.month.between(4, 7) & days.sleep_onset_min.notna()]
    work = nights[~nights.weekday.isin([4, 5])]
    free = nights[nights.weekday.isin([4, 5])]
    weekday = work.sleep_onset_min.mean()
    weekend = free.sleep_onset_min.mean()
    sjl = (weekend + free.wake_min.mean() - weekday - work.wake_min.mean()) / 2
    if min(len(work), len(free)) < 2:
        raise ValueError("insufficient night coverage")
    anomalies = days[["bedroom_c", "outside_c"]] - days.groupby("month")[
        ["bedroom_c", "outside_c"]
    ].transform("mean")
    summer = days[days.month.isin([6, 7, 8])]
    winter = days[days.month.isin([12, 1, 2])]
    return {
        "weekday_onset": weekday,
        "weekend_onset": weekend,
        "weekday_wake": work.wake_min.mean(),
        "weekend_wake": free.wake_min.mean(),
        "sjl": sjl,
        "weekday_onset_sd": work.sleep_onset_min.std(),
        "nights": len(nights),
        "hours": days.minutes.sum() / 60,
        "entries": (days.entries > 0).sum(),
        "multiple": (days.entries > 1).sum(),
        "entry_sd": days.first_min.std(),
        "entry_mad": days.first_min.diff().abs().mean(),
        "after_shower": days.after_shower.sum(),
        "after_door": days.after_door.sum(),
        "after_cooking": days.after_cooking.sum(),
        "p1_starts": days.p1_starts.sum(),
        "other_starts": days.other_starts.sum(),
        "p1_outside": days.p1_outside.sum(),
        "indoor_ar": anomalies.bedroom_c.autocorr(),
        "weather_ar": anomalies.outside_c.autocorr(),
        "same_day": anomalies.bedroom_c.corr(anomalies.outside_c),
        "lagged": anomalies.bedroom_c.corr(anomalies.outside_c.shift()),
        "winter_c": winter.bedroom_c.mean(),
        "winter_heat_h": winter.heat_min.mean() / 60,
        "summer_c": summer.bedroom_c.mean(),
        "band_starts": summer.band_starts.sum(),
        "cool_starts": summer.cool_starts.sum(),
        "band_ticks": summer.band_ticks.sum(),
        "cool_ticks": summer.cool_ticks.sum(),
        "night_use": summer.on_0200.mean(),
        "evening_use": summer.on_2200.mean(),
        **{k: summer[k].sum() for k in days.columns if k.startswith("degrees_")},
    }


def process(job):
    home, variant, expected = job
    base = BASE / variant
    record = read(base / "records" / (home + ".json"))
    if signature(record) != expected or not intact(base, record["files"]):
        raise ValueError(f"corrupted files {home} {variant}")
    filename = home + ".parquet"
    prefix = {"home": home, "station": record["station"], "variant": variant}
    days = pq.read_table(base / "sealed/days" / filename, use_threads=False).to_pandas()
    x = decision_columns(base / "examples" / filename)
    complete = pq.read_table(base / "sealed/ideal" / filename, use_threads=False)
    perfect = {k: complete[k].to_numpy() for k in complete.column_names}
    clean = windows(perfect)
    versions = [(variant, x)]
    if variant in MAIN:
        versions.append((variant + "_ideal", perfect))
    if variant == "revised":
        for link in ("standard_link", "random_link"):
            versions.append((link, decision_columns(base / link / filename)))
    streaks = []
    for version, data in versions:
        masks = windows(data)
        streaks.append(
            {
                **prefix,
                "variant": version,
                **counts(data),
                **{k + "_retained": (m & clean[k]).sum() for k, m in masks.items()},
            }
        )
    result = {
        "streaks": streaks,
        "calendar": [{**prefix, **calendar_stats(days)}],
        "pairs": [{**prefix, "lag": lag, **s} for lag, s in stability(x).items()],
    }
    if variant in MAIN:
        result["prediction"] = [
            {**prefix, "rule": "rolling", **rolling(x)},
            *[
                {**prefix, "rule": key, **after_streak(x, key)}
                for key in ("mode5", "range1_5", "exact5")
            ],
        ]
        result["status"] = [
            {**prefix, **dict(zip(*np.unique(x["label_status"], return_counts=True), strict=True))}
        ]
        result["monthly"] = [
            {
                **prefix,
                "month": m,
                "bedroom_c": vals.bedroom_c.mean(),
                "outside_c": vals.outside_c.mean(),
                "use_days": (vals.minutes > 0).mean(),
                "on_share": vals.minutes.mean() / 1440,
            }
            for m, vals in days.groupby("month")
        ]
    return result


def collect(workers):
    manifest = read(BASE / "manifest.json")
    homes = [YEAR.key(i) for i in evaluation()]
    if (
        manifest["id"] != identity()
        or manifest["homes"] != homes
        or manifest["variants"] != list(VARIANTS)
    ):
        raise ValueError("unexpected evaluation partition")
    jobs = [(home, v) for home in homes for v in VARIANTS]
    batch = [(home, v, sha) for (home, v), sha in zip(jobs, manifest["hashes"], strict=True)]
    records = {}
    with ProcessPoolExecutor(workers) as pool:
        for group in pool.map(process, batch, chunksize=4):
            for key, rows in group.items():
                records.setdefault(key, []).extend(rows)
    REDUCED.mkdir(parents=True, exist_ok=True)
    files = []
    for key, rows in records.items():
        tbl = pd.DataFrame(rows)
        if key in ("prediction", "status"):
            tbl = tbl.fillna(0)
        path = REDUCED / (key + ".parquet")
        tbl.to_parquet(path, index=False)
        files.append(path)
        print(key, len(tbl))
    files.append(BASE / "hourly.parquet")
    save(REDUCED / "manifest.json", {"id": identity(), "files": inventory(RUNS, files)})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workers", type=int, default=3)
    collect(cli.parse_args().workers)
