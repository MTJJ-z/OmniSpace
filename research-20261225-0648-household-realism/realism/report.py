"""Publish small checkable CSV tables. Read summaries, never reserved labels."""

import argparse
import hashlib
from math import sqrt
from pathlib import Path

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, signature
from homelearn.storage import intact, inventory

from . import ROOT
from .behavior import WIDTH, windows
from .benchmarks import hours, population, weights
from .datasets import RUNS, YEAR
from .evaluate import BASE, identity
from .extract import MAIN, REDUCED
from .replication import BASE as EXTRA_BASE
from .replication import EXTRA, freeze
from .weather_check import CACHE, compare

EVIDENCE = ROOT / "evidence"
REPORT = RUNS / "reports"


def wilson(k, n):
    if not n:
        return (np.nan, np.nan)
    z, p = 1.95996398454, k / n
    center = (p + z**2 / (2 * n)) / (1 + z**2 / n)
    width = z * sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / (1 + z**2 / n)
    return max(0, center - width), min(1, center + width)


def ratio(total, n):
    return total / n if n else np.nan


def streak_table(streaks, replica):
    output = []
    for name, frame in [*streaks.groupby("variant"), ("replication", replica)]:
        cols = [
            "days",
            "windows",
            "valid",
            "no_start",
            "starts",
            "settings",
            "heat",
            "unscored",
            "fifteen",
            "valid5",
            "start5",
            "mode5",
            "range1_5",
            "exact5",
            "off5",
            "compressed5",
        ]
        row = frame[cols].sum().to_dict()
        for col in ["starts", "valid5", "mode5", "range1_5", "exact5", "off5"]:
            row["homes_" + col] = (frame[col] > 0).sum()
        if row["valid"] != row["starts"] + row["no_start"] or not (
            row["exact5"] <= row["range1_5"] <= row["mode5"] <= row["start5"] <= row["valid5"]
        ):
            raise ValueError(name)
        if "mode5_retained" in frame and (frame.mode5_retained != frame.mode5).any():
            raise ValueError(f"unexpected new streak after missing packets {name}")
        row["share_mode5"] = row["homes_mode5"] / len(frame)
        row["lo"], row["hi"] = wilson(row["homes_mode5"], len(frame))
        row["start_rate"] = row["starts"] / row["valid"]
        row["strict_rate"] = row["mode5"] / row["windows"]
        row["conditional_rate"] = row["mode5"] / row["valid5"]
        output.append({"variant": name, "homes": len(frame), **row})
    output.append(
        {
            "variant": "replication_ideal",
            "homes": len(replica),
            **{k: replica[k + "_ideal"].sum() for k in ("valid5", "mode5", "exact5", "off5")},
            "homes_mode5": (replica.mode5_ideal > 0).sum(),
        }
    )
    return pd.DataFrame(output)


def sensitivities(streaks):
    result = []
    for a, b in [
        ("revised", "forced_entry"),
        ("revised", "independent"),
        ("revised", "stable"),
        ("revised", "shuffled"),
        ("revised", "standard_link"),
        ("revised", "random_link"),
        ("revised", "revised_ideal"),
        ("original", "original_ideal"),
    ]:
        for col in ("valid", "starts", "valid5", "mode5", "exact5"):
            wide = streaks.pivot(index="home", columns="variant", values=col)
            w = weights(len(wide))
            diff = w @ (wide[a] - wide[b]).to_numpy()
            lo, hi = np.quantile(diff[1:], [0.025, 0.975])
            result.append({"from": b, "to": a, "count": col, "change": diff[0], "lo": lo, "hi": hi})
    return pd.DataFrame(result)


def predictions(pred, extra):
    rows = []
    for (variant, rule), frame in pred.groupby(["variant", "rule"]):
        data = frame.sum(numeric_only=True).to_dict()
        rows.append(
            {
                "variant": variant,
                "rule": rule,
                "homes": len(frame),
                "scored_homes": (frame.n > 0).sum(),
                **data,
            }
        )
    for rule in ("mode5", "range1_5", "exact5"):
        data = {
            col.removeprefix(rule + "_"): int(extra[col].sum())
            for col in extra
            if col.startswith(rule + "_") and not col.endswith("_ideal")
        }
        data.update(modes=data["starts"], recommend=data["n"], wrong_start=data["n"] - data["starts"])
        data["brier"] = data["wrong_start"]
        rows.append(
            {
                "variant": "replication",
                "rule": rule,
                "homes": len(extra),
                "scored_homes": data["n"],
                **data,
            }
        )
    for row in rows:
        if row["rule"] != "rolling":
            if not (row["matched"] == row["n"] + row["missing"] <= row["qualified"] <= row["homes"]):
                raise ValueError(row)
            row["lo"], row["hi"] = wilson(row["starts"], row["n"])
        row["start_rate"] = ratio(row["starts"], row["n"])
        row["brier_mean"] = ratio(row["brier"], row["n"])
        row["mode_accuracy"] = ratio(row["correct"], row["modes"])
        row["temp_mae"] = ratio(row["error"], row["temps"])
        row["joint_hit"] = ratio(row["hit"], row["recommend"])
    return pd.DataFrame(rows)


def lag_table(pairs):
    rows = []
    for variant, block in pairs.groupby("variant"):
        wide = block.pivot(index="home", columns="lag", values="pairs")
        common = wide.index[(wide > 0).all(axis=1)]
        for name, frame in block.groupby("lag"):
            ps = frame.pairs.sum()
            same = frame[frame.home.isin(common)]
            rows.append(
                {
                    "variant": variant,
                    "lag": name,
                    "homes": (frame.pairs > 0).sum(),
                    "pairs": ps,
                    "exact": frame.exact.sum(),
                    "exact_share": frame.exact.sum() / ps,
                    "mae": frame.error.sum() / ps,
                    "common_homes": len(common),
                    "common_home_equal_exact": (same.exact / same.pairs).mean(),
                    "common_home_equal_mae": (same.error / same.pairs).mean(),
                }
            )
    return pd.DataFrame(rows)


def spread(calendar, streaks):
    combined = calendar.merge(
        streaks[["home", "variant", "valid", "starts"]], on=["home", "variant"], validate="one_to_one"
    )
    combined["start_rate"] = combined.starts / combined.valid
    rows = []
    for variant, frame in combined.groupby("variant"):
        for key in frame.select_dtypes("number"):
            if key.startswith("degrees_"):
                continue
            x = frame[key].dropna()
            rows.append(
                {
                    "variant": variant,
                    "metric": key,
                    "homes": len(x),
                    "mean": x.mean(),
                    "p10": x.quantile(0.1),
                    "p50": x.median(),
                    "p90": x.quantile(0.9),
                }
            )
    return pd.DataFrame(rows)


def load_inputs():
    reduced, follow = read(REDUCED / "manifest.json"), read(EXTRA_BASE / "manifest.json")
    if reduced["id"] != identity() or not intact(RUNS, reduced["files"]):
        raise ValueError("rerun realism.extract")
    if follow["id"] != freeze() or not intact(EXTRA_BASE, follow["files"]):
        raise ValueError("rerun realism.replication")
    extra = pd.read_parquet(EXTRA_BASE / "statistics.parquet")
    if extra.home.tolist() != [EXTRA.key(i) for i in range(EXTRA.homes)]:
        raise ValueError("replication homes")
    return extra


def example():
    """First exported home with a streak, plus the following day. No latent columns."""
    folder = BASE / "revised"
    before = [
        "day",
        "tick",
        "eligibility",
        "indoor",
        "outdoor",
        "humidity",
        "people",
        "guests",
        "exercise",
        "cooking",
        "showering",
        "door",
        "tv",
        "price",
        "workday",
    ]
    for home in read(BASE / "manifest.json")["homes"][:3]:
        path = home + ".parquet"
        after = pd.read_parquet(folder / "after" / path)
        indices = np.flatnonzero(windows({k: v.to_numpy() for k, v in after.items()})["mode5"])
        if indices.size and indices[0] < len(after) - 1:
            part = slice(indices[0] - WIDTH + 1, indices[0] + 2)
            pre = pd.read_parquet(folder / "before" / path, columns=before)
            pre = pre.astype({col: "float64" for col in pre.select_dtypes("float32")})
            return {home + "_before": pre.iloc[part].round(2), home + "_after": after.iloc[part]}
    raise ValueError("sample section needs review")


def compute():
    extra = load_inputs()

    def source(name):
        return pd.read_parquet(REDUCED / (name + ".parquet"))

    calendar, monthly, streaks = source("calendar"), source("monthly"), source("streaks")
    hourly, details = hours(pd.read_parquet(BASE / "hourly.parquet"))
    ref = pd.read_csv(CACHE / "years.csv", dtype={"station": str})
    weather = compare(ref, pd.read_parquet(CACHE / "simulated.parquet"))
    hist = calendar[calendar.variant.isin(MAIN)].groupby("variant").sum(numeric_only=True)
    settings = hist[[k for k in hist if k.startswith("degrees_")]].T
    if not (settings.sum(axis=0) == hist.cool_ticks).all():
        raise ValueError("incomplete summer setpoints")
    return {
        "benchmarks": pd.DataFrame(population(calendar, monthly) + hourly),
        "hourly": details,
        "weather": weather,
        "station_years": ref,
        "streaks": streak_table(streaks, extra),
        "sensitivity": sensitivities(streaks),
        "predictions": predictions(source("prediction"), extra),
        "daily_status": source("status")
        .groupby("variant")
        .sum(numeric_only=True)
        .astype("int64")
        .reset_index(),
        "lag": lag_table(source("pairs")),
        "households": spread(calendar, streaks),
        "monthly": monthly.groupby(["variant", "station", "month"])
        .mean(numeric_only=True)
        .reset_index(),
        "summer_setting_ticks": settings.rename_axis("setting").reset_index(),
        **example(),
    }


def output(directory):
    directory.mkdir(exist_ok=True, parents=True)
    tables = compute()
    files = []
    for key, tbl in tables.items():
        path = directory / (key + ".csv")
        tbl.to_csv(path, index=False, encoding="utf8", float_format="%.9g", lineterminator="\n")
        files.append(path)
    primary = read(BASE / "manifest.json")
    sources = {p.name: signature(p.read_text("utf8")) for p in sorted((ROOT / "realism").glob("*.py"))}
    save(
        directory / "manifest.json",
        {
            "run": primary["id"],
            "cohort": len(primary["homes"]),
            "channels": len(primary["channels"]),
            "original_rows_checked": YEAR.days * primary["original_equal"],
            "replication": read(EXTRA_BASE / "manifest.json")["cohort"],
            "environment": {k: v for k, v in primary["environment"].items() if k != "git"},
            "sources": sources,
            "files": inventory(directory, files),
        },
    )
    return tables


def verify(directory: Path = EVIDENCE):
    manifest = read(directory / "manifest.json")
    for name, check in manifest["files"].items():
        data = (directory / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != check["sha256"]:
            raise ValueError(name)
    for name, expected in manifest["sources"].items():
        if signature((ROOT / "realism" / name).read_text("utf8")) != expected:
            raise ValueError(name)
    if identity() != manifest["run"]:
        raise ValueError("source mismatch")
    print(len(manifest["files"]), "checked CSVs")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["run", "record", "verify", "compare"], default="run", nargs="?")
    mode = cli.parse_args().mode
    if mode == "verify":
        verify()
    else:
        dest = EVIDENCE if mode == "record" else REPORT
        result = output(dest)
        verify(dest)
        if mode == "compare":
            verify()
            for name in result:
                csv = name + ".csv"
                if (dest / csv).read_text("utf8") != (EVIDENCE / csv).read_text("utf8"):
                    raise ValueError(name)
            print("All recomputed tables match")
        print(dest)
