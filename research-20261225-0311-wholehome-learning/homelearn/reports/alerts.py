"""Would past visible corrections have warned us about the next error? Read-only, same policy traces."""

import argparse
from collections import deque

import numpy as np
import pyarrow.parquet as pq

from homelearn.loop import read_trace
from homelearn.reports.service import truth_hit
from homelearn.runtime import read, save, signature, source_signature
from homelearn.service.types import Signal
from homelearn.storage import intact, settings
from homelearn.studies.summary import ratio, table_csv

DEPTH = 3
MAX_AGE = 21


def signals(days):
    """Generate a score before looking at the response on the day being scored."""
    previous = deque(maxlen=DEPTH)
    version = None
    for i, d in enumerate(days):
        if d["day"] != i:
            raise ValueError("expected ordered days")
        if version != d["version"]:
            previous.clear()
            version = d["version"]
        if d["action"] == "off":
            continue
        if version is None:
            raise ValueError("command without consent")
        while previous and i - previous[0][0] > MAX_AGE:
            previous.popleft()
        yield i, sum(int(changed) for _, changed in previous)
        previous.append((i, d["origin"] in (Signal.ADJUST, Signal.QUICK_STOP)))


def inspect(days, truth):
    counts = np.zeros((DEPTH + 1, 4), dtype=np.int64)
    for day, level in signals(days):
        x = days[day]
        miss = not truth_hit(x["action"], x["target"], truth[day])
        hidden = miss and x["origin"] in (Signal.MASKED, Signal.UNKNOWN)
        counts[: level + 1] += (
            1,
            int(miss),
            int(hidden),
            int(x["origin"] in (Signal.ADJUST, Signal.QUICK_STOP)),
        )
    return counts


def summarize(counts):
    # Repeated executions and versions belonging to one family always stay together.
    homes = len(counts)
    totals = counts.sum(axis=0)
    all_actions, all_misses = totals[0, :2]
    estimates = [[] for _ in totals]
    rng = np.random.default_rng(91205)
    for _ in range(20):
        draw = counts[rng.integers(0, homes, (100, homes))].sum(axis=1)
        for i, _ in enumerate(totals):
            x = draw[:, i]
            good = x[:, 0] > 0
            estimates[i].extend(x[good, 1] / x[good, 0])
    output = []
    for level, rec in enumerate(totals):
        actions, misses, masked, changed = rec.tolist()
        lower, upper = (
            np.quantile(estimates[level], [0.025, 0.975]).tolist() if estimates[level] else (None, None)
        )
        output.append(
            {
                "minimum_prior_corrections": level,
                "homes": int(np.sum(counts[:, level, 0] > 0)),
                "actions": actions,
                "misses": misses,
                "successes": actions - misses,
                "silent_misses": masked,
                "next_observed_correction": changed,
                "risk": ratio(misses, actions),
                "lower": lower,
                "upper": upper,
                "miss_recall": ratio(misses, all_misses),
                "action_share": ratio(actions, all_actions),
                "visible_rate": ratio(changed, actions),
            }
        )
    return output


def study(cohort, verify=False):
    base = cohort.path
    folder = base / "loops" / "statistics"
    result = read(folder / "summary.json")
    panels = []
    for key in read(folder / "definition.json")["panel"]:
        marker = read(folder / "reports" / (key + ".json"))
        if marker["id"] != result["id"] or not intact(folder, marker["files"]):
            raise ValueError("policy trace changed")
        daily = read_trace(folder, key)["days"]
        y = pq.read_table(
            base / "sealed" / key / "outcomes.parquet", columns=["mode", "target"], use_threads=False
        ).to_pylist()
        if len(y) != len(daily):
            raise ValueError("mismatched observations")
        panels.append(inspect(daily, y))
    rows = summarize(np.stack(panels))
    total = result["counts"]
    if (
        rows[0]["actions"] != total["actions"]
        or rows[0]["successes"] != total["successful"]
        or rows[0]["silent_misses"] != total["unobserved_wrong"]
    ):
        raise ValueError("current decision count mismatch")
    report = {
        "analysis": "retrospective, no intervention or user-visible warnings",
        "policy": result["id"],
        "data": read(base / "dataset.json")["content"],
        "depth": DEPTH,
        "age": MAX_AGE,
        "metrics": rows,
        "code": source_signature("reports/alerts.py"),
    }
    path = base / "exploratory" / "alerts.json"
    if verify:
        if read(path) != report:
            raise ValueError("warning diagnostic mismatch")
    else:
        save(path, report)
        table_csv(path.with_suffix(".csv"), rows)
    print(
        cohort.name, "prior corrections and risk", [(r["actions"], r["risk"]) for r in rows], flush=True
    )
    return signature(report)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+", choices=["year", "blind"])
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    for name in args.cohorts:
        study(settings(name), args.verify)
