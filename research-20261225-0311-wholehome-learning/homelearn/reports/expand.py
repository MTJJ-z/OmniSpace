"""Extend the unchanged service policies to all remaining homes under separate output names."""

import argparse
from dataclasses import replace

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

from homelearn.freeze import check_seal
from homelearn.loop import Experiment, read_trace, run
from homelearn.reports.service import analyze, combine
from homelearn.reports.supplement import PAIRED, ratio_difference
from homelearn.runtime import ROOT, read, save
from homelearn.storage import settings
from homelearn.studies.summary import table_csv

EXTEND = ("tabpfn", "forest")


def folders():
    return {k: k + "-expanded" if k in EXTEND else k for k in read(ROOT / "configs" / "loops.json")}


def summarize(cohort):
    base = cohort.path / "loops"
    original = read(base / "common.json")
    panel = original["panel"]
    output = cohort.path / "exploratory"
    totals = {}
    for plan, folder in folders().items():
        data = read(base / folder / "households.json")
        if len(data) != cohort.homes or [r["key"] for r in data[: len(panel)]] != panel:
            raise ValueError("household mismatch")
        if plan in EXTEND:
            baseline = read(base / plan / "households.json")
            if data[: len(panel)] != baseline:
                raise ValueError("unexpected run-to-run difference in the original panel")
            for home in panel:
                if read_trace(base / folder, home) != read_trace(base / plan, home):
                    raise ValueError("old household trace changed for " + home)
        totals[plan] = data
    panels = {}
    pairs = []
    for test, offset in [("full", 0), ("additional", len(panel))]:
        group = {k: v[offset:] for k, v in totals.items()}
        if not group["statistics"]:
            raise ValueError("no new households")
        records = {k: combine(data) for k, data in group.items()}
        panels[test] = {"plans": records, "panel": [r["key"] for r in group["statistics"]]}
        for plan, values in group.items():
            if plan == "statistics":
                continue
            for name, (num, den) in PAIRED.items():
                effect = ratio_difference(values, group["statistics"], num, den)
                pairs.append({"panel": test, "plan": plan, "metric": name, **effect})
    out = {
        "analysis": "post-hoc extension",
        "sources": folders(),
        "replicated": len(panel),
        "dataset": read(cohort.path / "dataset.json")["content"],
        "panels": panels,
        "pairs": pairs,
    }
    save(output / "expanded.json", out)
    table_csv(output / "expanded.csv", pairs)
    print(
        cohort.name,
        len(panel),
        "original households reproduced per model and",
        cohort.homes - len(panel),
        "added",
        flush=True,
    )


def expand(cohort, plans, workers):
    if cohort.partition == "blind":
        check_seal(cohort)
    for name in plans:
        plan = replace(Experiment.load(name), name=folders()[name], limit=cohort.homes)
        run(cohort, plan, workers)
        analyze(cohort, plan.name)
    if all((cohort.path / "loops" / name / "summary.json").is_file() for name in folders().values()):
        summarize(cohort)
    if cohort.partition == "blind":
        check_seal(cohort)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+")
    cli.add_argument("--plans", nargs="+", choices=EXTEND, default=EXTEND)
    cli.add_argument("--workers", type=int, default=3)
    cli.add_argument("--summarize-only", action="store_true")
    args = cli.parse_args()
    for name in args.cohorts:
        if args.summarize_only:
            summarize(settings(name))
        else:
            expand(settings(name), args.plans, args.workers)
