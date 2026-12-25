"""Retrospective response to hidden setpoint changes. No simulator fields reach the policy."""

import argparse
from collections import Counter
from statistics import median

import pyarrow.parquet as pq

from homelearn.loop import read_trace
from homelearn.reports.service import truth_hit
from homelearn.runtime import read, save, signature, source_signature
from homelearn.storage import intact, settings
from homelearn.studies.summary import ratio, table_csv

HORIZONS = (7, 15, 30, 60)


def old_rule(trace, truth, start, window):
    days = trace["days"]
    if start < 0 or start + window > len(days) or len(days) != len(truth):
        raise ValueError("incomplete follow-up")
    version = days[start]["version"]
    if version is None:
        raise ValueError("expected an approved version")
    counts = Counter(homes=1)
    stage = "retained"
    for t in range(start, start + window):
        d, desired = days[t], truth[t]
        if d["day"] != t or desired["day"] != t or d["version"] != version:
            raise ValueError("inconsistent active version")
        if d["reply"] == "reject_update":
            counts["declined_update"] = 1
        if d["action"] != "off":
            counts["acted"] = 1
            counts["actions"] += 1
            if not truth_hit(d["action"], d["target"], desired):
                counts["any_miss"] = 1
                counts["misses"] += 1
                if d["origin"] in ("policy_only", "unobserved"):
                    counts["silent_misses"] += 1
                    counts["any_silent_miss"] = 1
                else:
                    counts["visible_misses"] += 1
        if d["next_version"] != version:
            if d["next_version"] is None and d["reply"] in ("disable", "reject_original"):
                stage = "stopped"
            elif d["next_version"] is not None and d["reply"] == "accept_update":
                stage = "updated"
            else:
                raise ValueError("version changed without a compatible user decision")
            break
    counts[stage] = 1
    if stage == "retained" and counts["any_miss"]:
        counts["retained_despite_miss"] = 1
    return counts


def outcomes(cohort):
    base = cohort.path
    plan = base / "loops" / "statistics"
    result = read(plan / "summary.json")
    definition = read(plan / "definition.json")
    if result["id"] != signature(definition):
        raise ValueError("policy changed")
    events = {k: Counter() for k in HORIZONS}
    changed, shifts = 0, []
    for key in definition["panel"]:
        profile = read(base / "sealed" / key / "profile.json")["profile"]
        start = profile["change"]
        if start < 0:
            continue
        changed += 1
        marker = read(plan / "reports" / (key + ".json"))
        if marker["id"] != result["id"] or not intact(plan, marker["files"]):
            raise ValueError("policy trace changed")
        trace = read_trace(plan, key)
        if trace["days"][start]["version"] is None:
            continue
        shifts.append(abs(profile["shift"]))
        truth = pq.read_table(
            base / "sealed" / key / "outcomes.parquet",
            columns=["day", "mode", "target"],
            use_threads=False,
        ).to_pylist()
        for days in HORIZONS:
            events[days].update(old_rule(trace, truth, start, days))
    if not shifts or len(shifts) != result["counts"]["active_during_change"]:
        raise ValueError("unmatched shift histories")
    rows = []
    for days, c in events.items():
        if (
            c["updated"] + c["stopped"] + c["retained"] != len(shifts)
            or c["misses"] != c["silent_misses"] + c["visible_misses"]
        ):
            raise ValueError("incomplete event categories")
        rows.append(
            {
                "days": days,
                "changed": changed,
                "active_at_shift": c["homes"],
                "median_abs_shift": median(shifts),
                **{
                    k: c[k]
                    for k in (
                        "updated",
                        "stopped",
                        "retained",
                        "declined_update",
                        "acted",
                        "any_miss",
                        "any_silent_miss",
                        "retained_despite_miss",
                        "actions",
                        "misses",
                        "silent_misses",
                        "visible_misses",
                    )
                },
                "silent_share": ratio(c["silent_misses"], c["misses"]),
            }
        )
    return {
        "plan": "statistics",
        "analysis": "post-hoc",
        "cohort": cohort.name,
        "policy": result["id"],
        "data": read(base / "dataset.json")["content"],
        "code": source_signature("reports/shift.py"),
        "metrics": rows,
    }


def study(cohort, verify=False):
    report = outcomes(cohort)
    dest = cohort.path / "exploratory" / "shift.json"
    if verify:
        if report != read(dest):
            raise ValueError("changed shift results")
    else:
        save(dest, report)
        table_csv(dest.with_suffix(".csv"), report["metrics"])
    print(cohort.name, "pre-change rule", report["metrics"][-1], flush=True)
    return signature(report)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+", choices=["year", "blind"])
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    for name in args.cohorts:
        study(settings(name), args.verify)
