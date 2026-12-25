"""Sensitivity of the same daily statistics policy to the required history and evidence gate."""

import argparse
from dataclasses import replace
from statistics import median

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

from homelearn.loop import Experiment, run
from homelearn.reports.service import analyze
from homelearn.reports.supplement import PAIRED, ratio_difference
from homelearn.runtime import read, save
from homelearn.storage import settings
from homelearn.studies.summary import table_csv


def variants():
    reference = Experiment.load("statistics")

    def variant(name, **changes):
        return replace(reference, name="statistics-" + name, gate=replace(reference.gate, **changes))

    return [
        reference,
        variant("n30", min_days=30, min_specific_days=30),
        variant("n60", min_days=60, min_specific_days=60),
        variant("precision90", min_precision=0.9),
        variant("checks10", minimum_predictions=10),
        variant("days14", validation_days=14),
    ]


def compare(cohort):
    rows = []
    effects = []
    methods = variants()
    ref = read(methods[0].path(cohort) / "households.json")
    for plan in methods:
        base = plan.path(cohort)
        data = read(base / "households.json")
        if [r["key"] for r in data] != [r["key"] for r in ref]:
            raise ValueError("different households in the sensitivity study")
        result = read(base / "summary.json")
        if read(base / "finished.json")["id"] != result["id"]:
            raise ValueError("summary not current")
        sample = result["counts"]
        rates = result["ratios"]
        dates = [r["first_offer"] for r in data if r["first_offer"] is not None]
        rows.append(
            {
                "method": plan.name,
                "support": plan.gate.min_specific_days,
                "gate": plan.gate.min_precision,
                "validation_days": plan.gate.validation_days,
                "min_predictions": plan.gate.minimum_predictions,
                "homes": len(data),
                "ever_offered": len(dates),
                "first_day_if_offered": median(dates) if dates else None,
                "offered_by_60": sum(d <= 60 for d in dates) / len(data),
                "offered_by_90": sum(d <= 90 for d in dates) / len(data),
                "offers": sample["exposed"],
                "actions": sample.get("actions", 0),
                **{k: rates[k] for k in PAIRED},
            }
        )
        if plan != methods[0]:
            for label, (a, b) in PAIRED.items():
                effects.append(
                    {"method": plan.name, "metric": label, **ratio_difference(data, ref, a, b)}
                )
    output = cohort.path / "exploratory"
    save(output / "startup.json", {"analysis": "post-hoc", "metrics": rows, "contrasts": effects})
    table_csv(output / "startup.csv", rows)
    table_csv(output / "startup-deltas.csv", effects)
    print(
        cohort.name,
        [(r["method"], r["ever_offered"], r["first_day_if_offered"]) for r in rows],
        flush=True,
    )


def experiment(cohort, workers):
    for plan in variants()[1:]:
        run(cohort, plan, workers)
        analyze(cohort, plan.name)
    compare(cohort)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+")
    cli.add_argument("--workers", type=int, default=2)
    args = cli.parse_args()
    for name in args.cohorts:
        experiment(settings(name), args.workers)
