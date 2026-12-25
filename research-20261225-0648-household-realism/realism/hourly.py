"""Post-freeze comparison to Hunan University Journal 2026, table 1."""

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from homelearn.contracts import AC, DAY
from homelearn.runtime import read
from homelearn.storage import parquet

from .climate import month
from .datasets import YEAR, evaluation
from .evaluate import BASE, diagnostics, identity
from .world import generate

# Derived weighted averages (%) of the published profiles, not raw device logs.
REFERENCE = {
    "cool": [
        60.25,
        59.23,
        57.98,
        56.38,
        54.86,
        50.72,
        43.8,
        34.45,
        27,
        22.98,
        22.47,
        22.71,
        27.34,
        29.73,
        30.34,
        30.42,
        29.27,
        26.11,
        27.48,
        35.55,
        51.5,
        60.73,
        65.66,
        63.84,
    ],
    "heat": [
        46.11,
        45.23,
        44.26,
        42.49,
        41.96,
        42.34,
        41.62,
        38.87,
        28.62,
        18.63,
        19.69,
        17.01,
        16.19,
        15.4,
        13.88,
        14.37,
        15.44,
        17.89,
        29.2,
        42.84,
        58.75,
        67.64,
        69.07,
        61.74,
    ],
}


def hourly_counts(world):
    s = world.signals
    months = month(s["home.calendar.day_of_year"][::DAY])
    modes = s[AC + ".mode"].reshape(-1, 24, DAY // 24)
    rows = []
    for name, mode, period in [("cool", 1, [7, 8]), ("heat", 2, [12, 1])]:
        used = modes[np.isin(months, period)] == mode
        hours = used.sum(axis=(0, 2))
        active = int(used.any(axis=(1, 2)).sum())
        for h, ticks in enumerate(hours):
            rows.append(
                {"mode": name, "hour": h, "ticks": int(ticks), "days": len(used), "active": active}
            )
    return rows


def check_home(job):
    i, variant = job
    home = YEAR.key(i)
    trajectory = generate(YEAR, i, variant)
    stored = pq.read_table(BASE / variant / "sealed/days" / (home + ".parquet"))
    # Arrow considers two NaNs unequal even when the same night is missing in both copies.
    if not stored.to_pandas().equals(diagnostics(trajectory).to_pandas()):
        raise ValueError(f"trajectory changed for {variant} {home}")
    return [{"home": home, "variant": variant, **row} for row in hourly_counts(trajectory)]


def generate_counts(workers):
    if read(BASE / "manifest.json")["id"] != identity():
        raise RuntimeError("refresh paired worlds first")
    jobs = [(i, variant) for i in evaluation() for variant in ("original", "revised")]
    with ProcessPoolExecutor(workers) as pool:
        table = pa.Table.from_pylist([row for rows in pool.map(check_home, jobs) for row in rows])
    parquet(BASE / "hourly.parquet", table)
    print(len(jobs), "matching trajectories", len(table), "hourly rows")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workers", type=int, default=3)
    generate_counts(cli.parse_args().workers)
