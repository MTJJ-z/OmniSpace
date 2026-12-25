"""Exploratory read-only diagnostics on frozen predictions; never used in model selection."""

import argparse
from collections import Counter, defaultdict

import numpy as np
import pyarrow.parquet as pq

from homelearn.freeze import check_seal
from homelearn.loop import read_trace
from homelearn.runtime import read, save
from homelearn.storage import settings
from homelearn.studies.summary import interval, table_csv


def distinct_history(rows):
    by_case = defaultdict(dict)
    for row in rows:
        if row["group"] not in ("cool", "heat"):
            continue
        arm = by_case[row["group"], row["model"], row["home"]]
        if row["features"] in arm:
            raise ValueError("duplicate prediction")
        arm[row["features"]] = row
    changed = defaultdict(list)
    sizes = Counter()
    for (group, model, _), pair in sorted(by_case.items()):
        a, b = pair["specific"], pair["mixed"]
        if (a["test_days"], a["actual"]) != (b["test_days"], b["actual"]):
            raise ValueError("cannot compare scores for different futures")
        sizes[group, model] += 1
        if a["train_days"] != b["train_days"]:
            changed[group, model].append((a["loss"], b["loss"]))
        elif a["loss"] != b["loss"]:
            raise ValueError("same history scored differently")
    output = []
    for (group, model), data in sorted(changed.items()):
        specific, mixed = np.asarray(data).T
        diff = specific - mixed
        lo, hi = interval(diff)
        output.append(
            {
                "group": group,
                "model": model,
                "eligible": sizes[group, model],
                "different": len(diff),
                "mixed": float(mixed.mean()),
                "specific": float(specific.mean()),
                "delta": float(diff.mean()),
                "lower": lo,
                "upper": hi,
            }
        )
    return output


def mode_subset(cohort):
    base = cohort.path / "studies" / "challenge"
    meta = read(base / "definition.json")
    original = read(base / "summary.json")
    rows = (
        r
        for key in meta["panel"]
        for r in pq.read_table(base / "forecasts" / (key + ".parquet"), use_threads=False).to_pylist()
    )
    results = distinct_history(rows)
    expected = {
        (v["group"], v["model"]): v
        for v in original["metrics"]
        if v["arm"] == "specific" and v["different"]
    }
    if len(results) != len(expected):
        raise ValueError("incomplete paired results")
    for r in results:
        ref = expected[r["group"], r["model"]]
        if r["different"] != ref["different"] or not np.isclose(
            r["delta"] * r["different"], ref["delta"] * ref["homes"]
        ):
            raise ValueError("paired losses do not reconcile")
    return results


def need_bucket(day, wish):
    """Exactly one outcome for every natural demand; measure false starts outside this denominator."""
    if wish["mode"] == "off":
        return "unwanted" if day["action"] != "off" else "no_demand"
    if not day["eligible"]:
        return "no_cue"
    if day["version"] is None:
        return "no_approval"
    if day["action"] == "off":
        return "not_triggered"
    if day["action"] != wish["mode"]:
        return "mode_miss"
    if abs(day["target"] - wish["target"]) > 1:
        return "target_miss"
    return "successful"


NEEDS = ("no_cue", "no_approval", "not_triggered", "mode_miss", "target_miss", "successful")


def funnel(cohort, plan):
    base = cohort.path / "loops" / plan
    totals = Counter()
    without_rule = Counter()
    for row in read(base / "households.json"):
        key = row["key"]
        trace = read_trace(base, key)
        truth = pq.read_table(
            cohort.path / "sealed" / key / "outcomes.parquet",
            columns=["mode", "target"],
            use_threads=False,
        ).to_pylist()
        breaks = Counter()
        ever_approved = False
        for day, wish in zip(trace["days"], truth, strict=True):
            reason = need_bucket(day, wish)
            breaks[reason] += 1
            if reason == "no_approval":
                if ever_approved:
                    without_rule["after_stop"] += 1
                elif row["first_offer"] is None or day["day"] + 1 <= row["first_offer"]:
                    without_rule["before_review"] += 1
                else:
                    without_rule["before_accept"] += 1
            ever_approved |= day["next_version"] is not None
        stats = Counter(row["counts"])
        if (
            sum(breaks[k] for k in NEEDS) != stats["natural"]
            or breaks["successful"] != stats["successful"]
            or breaks["unwanted"] != stats["unwanted"]
            or breaks["no_cue"] != stats["natural"] - stats["activatable"]
            or sum(breaks[k] for k in ("mode_miss", "target_miss", "successful", "unwanted"))
            != stats["actions"]
        ):
            raise ValueError("outcomes do not reconcile for " + key)
        totals.update(breaks)
    if sum(without_rule.values()) != totals["no_approval"]:
        raise ValueError("unclassified approval status")
    total = sum(totals[k] for k in NEEDS)
    return {
        "natural": total,
        "counts": {k: totals[k] for k in NEEDS},
        "share": {k: totals[k] / total for k in NEEDS},
        "no_approval": dict(without_rule),
        "unwanted": totals["unwanted"],
    }


PAIRED = {
    "accuracy": ("successful", "actions"),
    "coverage": ("successful", "natural"),
    "unwanted": ("unwanted", "actions"),
    "adoption": ("adopted", "exposed"),
    "savings_per_home": ("manual_saved", "homes"),
    "delta_cost": ("extra_cost", "homes"),
}


def ratio_difference(arm, control, numerator, denominator, times=2000):
    """Resample households jointly and recompute each pooled ratio, including zero-action homes."""
    if not arm or len(arm) != len(control) or [r["key"] for r in arm] != [r["key"] for r in control]:
        raise ValueError("unmatched households")

    def matrix(data):
        return np.array(
            [[r["counts"].get(numerator, 0), r["counts"].get(denominator, 0)] for r in data], dtype=float
        )

    a, b = matrix(arm), matrix(control)

    def pooled(x):
        if x[:, 1].sum() <= 0:
            raise ValueError("no denominator")
        return float(x[:, 0].sum() / x[:, 1].sum())

    rng = np.random.default_rng(713)
    selector = rng.integers(0, len(a), (times, len(a)))
    u, v = a[selector].sum(axis=1), b[selector].sum(axis=1)
    ok = (u[:, 1] > 0) & (v[:, 1] > 0)
    diff = u[ok, 0] / u[ok, 1] - v[ok, 0] / v[ok, 1]
    lo, hi = np.quantile(diff, [0.025, 0.975]).tolist()
    return {
        "homes": len(arm),
        "draws": int(ok.sum()),
        "arm": pooled(a),
        "statistics": pooled(b),
        "delta": pooled(a) - pooled(b),
        "lower": lo,
        "upper": hi,
    }


def comparisons(cohort):
    base = cohort.path / "loops"
    common = read(base / "common.json")
    panel = common["panel"]
    stats = {k: read(base / k / "households.json")[: len(panel)] for k in common["plans"]}
    rows = []
    for plan, data in stats.items():
        if [r["key"] for r in data] != panel:
            raise ValueError("unexpected panel")
        if plan == "statistics":
            continue
        for key, (num, den) in PAIRED.items():
            diff = ratio_difference(data, stats["statistics"], num, den)
            for model, metric in ((plan, "arm"), ("statistics", "statistics")):
                if not np.isclose(diff[metric], common["plans"][model]["ratios"][key]):
                    raise ValueError("effect size not reproducible")
            rows.append({"plan": plan, "metric": key, **diff})
    return rows


def supplement(cohort):
    if cohort.partition == "blind":
        check_seal(cohort)
    output = cohort.path / "exploratory"
    result = {
        "analysis": "post-hoc",
        "dataset": read(cohort.path / "dataset.json")["content"],
        "modes": mode_subset(cohort),
        "service": comparisons(cohort),
        "coverage": funnel(cohort, "statistics"),
    }
    save(output / "supplement.json", result)
    for key in ("modes", "service"):
        table_csv(output / (key + ".csv"), result[key])
    print(cohort.name, result["coverage"], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+")
    for name in cli.parse_args().cohorts:
        supplement(settings(name))
