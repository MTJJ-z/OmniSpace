"""Use NOAA daily statistics only for exterior comparison. No station records enter simulations."""

import argparse
from calendar import monthrange
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from homelearn.contracts import DAY, STEP_MIN
from homelearn.runtime import signature, writing
from homelearn.world.calendar import calendar, weather
from homelearn.world.house import sample_profile

from .climate import NORMALS, climate, month, station
from .datasets import RUNS, YEAR, evaluation
from .evaluate import BASE

CACHE = RUNS / "ghcn"
URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/"
FIRST, LAST = 2015, 2024


def load_station(code, download=False):
    if code not in NORMALS:
        raise ValueError(code)
    name = "CHM000" + code
    path = CACHE / (name + ".dly")
    if not path.is_file() and download:
        with urlopen(URL + path.name, timeout=40) as response, writing(path) as tmp:
            tmp.write_bytes(response.read())
    return parse(path, name)


def parse(path: Path, name: str):
    unique, values = set(), {}
    for line in path.read_text(encoding="ascii").splitlines():
        if len(line) != 269 or line[:11] != name:
            raise ValueError(path)
        year, m = int(line[11:15]), int(line[15:17])
        if line[17:21] != "TAVG" or not FIRST <= year <= LAST:
            continue
        if (year, m) in unique:
            raise ValueError("duplicate month")
        unique.add((year, m))
        for d in range(monthrange(year, m)[1]):
            ix = 21 + d * 8
            value = int(line[ix : ix + 5])
            quality, source = line[ix + 6 : ix + 8]
            if quality == " " and source == "S" and value != -9999:
                values[pd.Timestamp(year, m, d + 1)] = value / 10
    span = pd.date_range(f"{FIRST}-01-01", f"{LAST}-12-31")
    return pd.Series(values, dtype=float).reindex(span)


def measure(values, months):
    temp = pd.Series(np.asarray(values, dtype=float))
    residual = temp - temp.groupby(np.asarray(months)).transform("mean")
    roll = temp.rolling(5)
    return {
        "days": int(temp.notna().sum()),
        "possible": len(temp),
        "windows": int(roll.min().notna().sum()),
        "warm5": int((roll.min() >= 28).sum()),
        "cold5": int((roll.max() <= 10).sum()),
        "lag1": residual.autocorr(),
        "step": temp.diff().abs().mean(),
        **{f"m{m}": float(v) for m, v in temp.groupby(np.asarray(months)).mean().items()},
    }


def station_years(download=False):
    rows = []
    for code in NORMALS:
        daily = load_station(code, download)
        for year, series in daily.groupby(daily.index.year):
            row = measure(series.to_numpy(), series.index.month)
            if row["days"] < 0.9 * row["possible"] or not np.isfinite(list(row.values())).all():
                raise ValueError(f"incomplete year {code} {year}")
            rows.append(
                {
                    "station": code,
                    "year": year,
                    **row,
                    "digest": signature(series.fillna(-9999).tolist()),
                }
            )
    return pd.DataFrame(rows)


def simulated():
    shift = 8 * 60 // STEP_MIN  # Source S days end at 24 UTC (08:00 China standard time).
    rows = []
    for i in evaluation():
        seed = YEAR.seed_at(i)
        home = YEAR.key(i)
        p = sample_profile(home, seed, YEAR.days)
        c = calendar(p, seed, YEAR.days, False)
        for variant in ("original", "revised"):
            if variant == "original":
                weather(c, p, seed, False)
            else:
                climate(c, p, seed)
            t = c["temp"].astype("f4")
            recorded = pq.read_table(
                BASE / variant / "sealed/days" / (home + ".parquet"), columns=["outside_c"]
            )["outside_c"].to_numpy()
            np.testing.assert_array_equal(t.reshape(-1, DAY).mean(axis=1), recorded)
            utc = t[shift : shift - DAY].reshape(-1, DAY).mean(axis=1)
            months = month(c["day_of_year"][::DAY][:-1])
            rows.append(
                {"station": station(seed), "variant": variant, "home": home, **measure(utc, months)}
            )
    return pd.DataFrame(rows)


def compare(measured, synthetic):
    rows = []
    for code, group in measured.groupby("station"):
        for first in (2021, FIRST):
            subset = group[group.year >= first]
            cols = [f"m{i}" for i in range(1, 13)]

            def metrics(frame, cols=cols, subset=subset):
                return {
                    "lag1": frame.lag1.mean(),
                    "step_c": frame.step.mean(),
                    "hot5_pct": frame.warm5.sum() / frame.windows.sum() * 100,
                    "cold5_pct": frame.cold5.sum() / frame.windows.sum() * 100,
                    "monthly_mae_c": (frame[cols].mean() - subset[cols].mean()).abs().mean(),
                }

            ref = metrics(subset)
            for variant, sim in synthetic[synthetic.station == code].groupby("variant"):
                for key, value in metrics(sim).items():
                    rows.append(
                        {
                            "station": code,
                            "period": f"{first}-{LAST}",
                            "metric": key,
                            "variant": variant,
                            "reference": ref[key],
                            "estimate": value,
                            "abs_error": abs(ref[key] - value),
                            "homes": len(sim),
                            "station_days": subset.days.sum(),
                            "complete_windows": subset.windows.sum(),
                        }
                    )
    return pd.DataFrame(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    measured = station_years(parser.parse_args().download)
    synthetic = simulated()
    measured.to_csv(CACHE / "years.csv", index=False, float_format="%.9f")
    synthetic.to_parquet(CACHE / "simulated.parquet", index=False)
    print(compare(measured, synthetic).query("period == '2021-2024'").round(3).to_string(index=False))
