"""Compare the actual decision days, including households that never activated a plan."""

import argparse
from collections import Counter, defaultdict
from statistics import median

import pyarrow.parquet as pq

from homelearn.loop import read_trace
from homelearn.reports.service import truth_hit
from homelearn.runtime import read, save
from homelearn.storage import settings
from homelearn.studies.summary import ratio, table_csv


def inspect(trace, wishes):
    commands = {}
    hits = set()
    changes = []
    for t, wish in zip(trace["days"], wishes, strict=True):
        if t["day"] != wish["day"]:
            raise ValueError("unordered truth panel")
        if t["action"] != "off":
            commands[t["day"]] = (t["action"], t["target"])
            if truth_hit(t["action"], t["target"], wish):
                hits.add(t["day"])
        if t["offer"]:
            changes.append((t["day"], t["reply"]))
    return commands, hits, changes


def compare(home, left, right):
    a, first, offers = left
    b, second, proposals = right
    pairs = a.keys() & b.keys()
    return {
        "home": home,
        "identical_actions": int(a == b),
        "same_review_dates_and_replies": int(offers == proposals),
        "same_hit_days": int(first == second),
        "same_hit_count": int(len(first) == len(second)),
        "more_for_statistics": int(len(first) > len(second)),
        "more_for_tabpfn": int(len(first) < len(second)),
        "either_on": len(a.keys() | b.keys()),
        "only_statistics_on": len(a.keys() - b.keys()),
        "only_tabpfn_on": len(b.keys() - a.keys()),
        "both_on": len(pairs),
        "different_command": sum(a[i] != b[i] for i in pairs),
        "both_hit": len(first & second),
        "only_statistics_hit": len(first - second),
        "only_tabpfn_hit": len(second - first),
        "statistics_hits": len(first),
        "tabpfn_hits": len(second),
    }


def calibrate(rows):
    counts = defaultdict(Counter)
    delays = defaultdict(list)
    for row in rows:
        chosen = {s["version"]: s for s in row["matched"]}
        for version in chosen.values():
            score = version["screen"]
            bucket = "100" if score >= 1 - 1e-10 else "90to100" if score >= 0.90 else "80to90"
            for key in (bucket, "all"):
                c = counts[key]
                c.update(
                    {
                        "versions": 1,
                        "screen": score,
                        "before": version["before"],
                        "after": version["after"],
                    }
                )
                delays[key].append(version["delay"])
    result = {}
    for k, c in counts.items():
        result[k] = {
            "n": c["versions"],
            "next_six_median_days": median(delays[k]),
            **{m: c[m] / c["versions"] for m in ("screen", "before", "after")},
        }
    return result


def stages(base, plan):
    records = read(base / plan / "households.json")
    n = len(records)
    result = {}
    timing = defaultdict(list)
    for item in records:
        trace = read_trace(base / plan, item["key"])
        candidate = next((e["day"] + 1 for e in trace["journal"] if e["kind"] == "candidate"), None)
        approved = next((e["approved"] + 1 for e in trace["versions"]), None)
        action = next((e["day"] + 1 for e in trace["days"] if e["action"] != "off"), None)
        lineup = [candidate, item["first_offer"], approved, action]
        for name, time in zip(("candidate", "offered", "approved", "executed"), lineup, strict=True):
            if time is not None:
                timing[name].append(time)
        for i in range(1, len(lineup)):
            if lineup[i] is not None and (lineup[i - 1] is None or lineup[i] < lineup[i - 1]):
                raise ValueError("stage happened before its precondition")
        if action is not None and action <= approved:
            raise ValueError("same-day automation")
    for stage, times in timing.items():
        result[stage] = {
            "homes": len(times),
            "median_day": median(times),
            "cumulative": [
                {
                    "day": day,
                    "homes": sum(t <= day for t in times),
                    "fraction": sum(t <= day for t in times) / n,
                }
                for day in (15, 30, 45, 60, 90, 180, 365)
            ],
        }
    return result


def analyze(cohort):
    folder = cohort.path / "exploratory"
    ext = read(folder / "expanded.json")
    base = cohort.path / "loops"
    first, second = "statistics", ext["sources"]["tabpfn"]
    panel = ext["panels"]["full"]
    records = []
    for home in panel["panel"]:
        wishes = pq.read_table(
            cohort.path / "sealed" / home / "outcomes.parquet",
            columns=["day", "mode", "target"],
            use_threads=False,
        ).to_pylist()
        a, b = (inspect(read_trace(base / plan, home), wishes) for plan in (first, second))
        records.append(compare(home, a, b))
    total = Counter()
    for row in records:
        total.update({k: v for k, v in row.items() if k != "home"})
    if total["more_for_statistics"] + total["more_for_tabpfn"] + total["same_hit_count"] != cohort.homes:
        raise ValueError("miscounted households")
    for k in ("statistics", "tabpfn"):
        expected = panel["plans"][k]["counts"]
        if (
            total[k + "_hits"] != expected["successful"]
            or total["only_" + k + "_on"] + total["both_on"] != expected["actions"]
        ):
            raise ValueError("miscounted actions or hits")
    stats = read(base / first / "households.json")
    screened = calibrate(stats)
    if screened["all"]["n"] != panel["plans"]["statistics"]["matched"]["versions"]:
        raise ValueError("miscounted versions")
    total["overlap_rate"] = ratio(total["both_on"], total["either_on"])
    report = {
        "data": ext["dataset"],
        "households": cohort.homes,
        "comparison": dict(total),
        "statistics_stages": stages(base, first),
        "statistics_screen_by_version": screened,
    }
    save(folder / "outcomes.json", report)
    table_csv(folder / "outcomes.csv", records)
    print(cohort.name, report["comparison"], screened, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+")
    for name in cli.parse_args().cohorts:
        analyze(settings(name))
