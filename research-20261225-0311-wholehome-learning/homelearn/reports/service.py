"""Reconcile selection, execution and consent under the same versions; build a disposable SQLite projection."""

import argparse
import sqlite3
from collections import Counter, defaultdict

import numpy as np
import pyarrow.parquet as pq

from homelearn.loop import read_trace
from homelearn.runtime import ROOT, encode, read, save, signature, writing
from homelearn.storage import intact, settings
from homelearn.studies.summary import interval, ratio, table_csv


def truth_hit(mode, target, wish):
    return mode == wish["mode"] and abs(target - wish["target"]) <= 1


def equal_windows(trace, truth, k=6):
    """Compare the last k would-start days before approval to the first k starts of that version."""
    proposals = {}
    runs = defaultdict(list)
    prior = defaultdict(list)
    for d in trace["days"]:
        if d["candidate"] != "off":
            prior[d["trial"]].append(d)
        if d["reply"] in ("accept", "accept_update"):
            proposals[d["next_version"]] = d
        if d["action"] != "off":
            runs[d["version"]].append(d)
    results = []
    for version, decision in proposals.items():
        test = prior[decision["trial"]][-k:]
        future = runs[version][:k]
        if len(test) != k or len(future) != k:
            continue
        shadow = sum(truth_hit(d["candidate"], d["candidate_target"], truth[d["day"]]) for d in test)
        live = sum(truth_hit(d["action"], d["target"], truth[d["day"]]) for d in future)
        results.append(
            {
                "version": version,
                "before": shadow / k,
                "after": live / k,
                "screen": decision["precision"],
                "delay": future[-1]["day"] - decision["day"],
            }
        )
    return results


def manual_balance(trace, counts):
    # A manual start plus its setpoint is one command. A manual off is another.
    # An unnecessary automation adds a switch-off. A resident changing an active setting costs one command.
    adjusted = 0
    for event in trace["interventions"]:
        mode, temperature = event["mode"], event["target"]
        if mode[2] and (mode[2] != mode[0] or temperature[2] != temperature[0]):
            adjusted += 1
    return counts.get("actions", 0) - 2 * counts.get("unwanted", 0) - adjusted


def combine(records):
    counts = Counter()
    for r in records:
        counts.update(r["counts"])
    start = [r["first_offer"] for r in records if r["first_offer"] is not None]
    delay = [r["update_after_change_days"] for r in records if r["update_after_change_days"] is not None]
    matched = [r for r in records if r["matched"]]
    pairs = [v for r in matched for v in r["matched"]]
    diffs = [float(np.mean([x["after"] - x["before"] for x in r["matched"]])) for r in matched]
    paired = {"homes": len(matched), "versions": len(pairs)}
    if pairs:
        for k in ("before", "after", "screen", "delay"):
            paired[k] = float(np.mean([np.mean([x[k] for x in r["matched"]]) for r in matched]))
        paired["ci"] = interval(diffs)
    scores = {}
    for label, a, b in [
        ("accuracy", "successful", "actions"),
        ("correct_mode", "same_mode", "actions"),
        ("exact", "exact", "actions"),
        ("adoption", "adopted", "exposed"),
        ("adopted_homes", "home_adopted", "homes"),
        ("exposed_homes", "home_exposed", "homes"),
        ("update_adoption", "accept_update", "proposed_updates"),
        ("unwanted", "unwanted", "actions"),
        ("corrections", "corrections", "actions"),
        ("masked", "masked", "actions"),
        ("coverage", "successful", "natural"),
        ("savings_per_home", "manual_saved", "homes"),
        ("active_fraction", "active_days", "days"),
        ("screen", "precision_sum", "exposed"),
        ("shadow_truth", "shadow_truth_hits", "shadow_truth_count"),
        ("late_update", "later_update", "active_during_change"),
    ]:
        scores[label] = ratio(counts[a], counts[b])
    scores["delta_kwh"] = (counts["kwh"] - counts["baseline_kwh"]) / counts["homes"]
    scores["delta_cost"] = counts["extra_cost"] / counts["homes"]
    scores["first_median"] = float(np.median(start)) if start else None
    scores["first_p90"] = float(np.quantile(start, 0.9)) if start else None
    scores["change_update_median"] = float(np.median(delay)) if delay else None
    scores["missed_errors"] = ratio(counts["unobserved_wrong"], counts["actions"] - counts["successful"])
    return {"counts": dict(counts), "ratios": scores, "matched": paired}


def analyze(cohort, name):
    base = cohort.path / "loops" / name
    definition = read(base / "definition.json")
    finished = read(base / "finished.json")
    if signature(definition) != finished["id"] or definition["cohort"] != cohort.info():
        raise ValueError("wrong collection")
    records = []
    hashes = []
    with writing(base / "registry.sqlite") as tmp:
        db = sqlite3.connect(tmp)
        try:
            db.executescript("""
                CREATE TABLE homes(home TEXT PRIMARY KEY, counters TEXT NOT NULL);
                CREATE TABLE journal(home TEXT, seq INTEGER, day INTEGER, type TEXT,
                    trial INTEGER, payload TEXT NOT NULL, PRIMARY KEY(home,seq));
                CREATE TABLE versions(home TEXT, version INTEGER, approved INTEGER,
                    mode TEXT, trigger INTEGER, target INTEGER, PRIMARY KEY(home,version));
                CREATE TABLE matched(home TEXT, version INTEGER, before REAL, after REAL, delay INTEGER,
                    PRIMARY KEY(home,version));
                CREATE INDEX reviews ON journal(type,home,day);
            """)
            for key in definition["panel"]:
                r = read(base / "reports" / (key + ".json"))
                hashes.append(signature(r))
                if r["id"] != finished["id"] or not intact(base, r["files"]):
                    raise ValueError(f"damaged replay {key}")
                trace = read_trace(base, key)
                truth = pq.read_table(
                    cohort.path / "sealed" / key / "outcomes.parquet",
                    columns=["mode", "target"],
                    use_threads=False,
                ).to_pylist()
                matched = equal_windows(trace, truth)
                r["matched"] = matched
                r["counts"]["manual_saved"] = manual_balance(trace, r["counts"])
                r["counts"]["warning_homes"] = int(bool(r["warnings"]))
                db.execute("INSERT INTO homes VALUES (?,?)", (key, encode(r["counts"])))
                db.executemany(
                    "INSERT INTO journal VALUES (?,?,?,?,?,?)",
                    [
                        (key, j, v["day"], v["kind"], v["trial"], encode(v))
                        for j, v in enumerate(trace["journal"])
                    ],
                )
                db.executemany(
                    "INSERT INTO versions VALUES (?,?,?,?,?,?)",
                    [
                        (
                            key,
                            v["number"],
                            v["approved"],
                            v["rule"]["mode"],
                            v["rule"]["trigger"],
                            v["rule"]["target"],
                        )
                        for v in trace["versions"]
                    ],
                )
                db.executemany(
                    "INSERT INTO matched VALUES (?,?,?,?,?)",
                    [(key, v["version"], v["before"], v["after"], v["delay"]) for v in matched],
                )
                records.append(r)
            if signature(hashes) != finished["result"]:
                raise ValueError("replay checksums changed")
            db.commit()
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ArithmeticError("broken registry")
        finally:
            db.close()
    result = {"id": finished["id"], "name": name, **combine(records)}
    save(base / "summary.json", result)
    save(
        base / "households.json",
        [{k: v for k, v in r.items() if k not in ("id", "files", "warnings")} for r in records],
    )
    table_csv(
        base / "households.csv",
        [{"home": r["key"], "first_offer": r["first_offer"], **r["counts"]} for r in records],
    )
    print(
        name,
        result["counts"]["homes"],
        "homes",
        result["counts"].get("actions", 0),
        "actions",
        "accuracy",
        result["ratios"]["accuracy"],
        "adoption",
        result["ratios"]["adoption"],
        flush=True,
    )
    return result


def matched_panel(cohort, plans, limit):
    artifacts = {}
    panels = {}
    for name in plans:
        base = cohort.path / "loops" / name
        if read(base / "finished.json")["id"] != read(base / "summary.json")["id"]:
            raise ValueError("outdated summary")
        rows = read(base / "households.json")[:limit]
        panels[name] = [r["key"] for r in rows]
        artifacts[name] = combine(rows)
    if any(p != panels[plans[0]] for p in panels.values()):
        raise ValueError("mismatched panel")
    save(cohort.path / "loops" / "common.json", {"panel": panels[plans[0]], "plans": artifacts})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort")
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    plans = read(ROOT / "configs" / "loops.json")
    cohort = settings(args.cohort)
    for name in args.names or plans:
        analyze(cohort, name)
    if all((cohort.path / "loops" / name / "summary.json").exists() for name in plans):
        matched_panel(cohort, list(plans), min(p["limit"] for p in plans.values()))
