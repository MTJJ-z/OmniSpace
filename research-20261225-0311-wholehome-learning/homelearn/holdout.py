"""Freeze a before/after protocol, then run the alternate synthetic population without tuning."""

import argparse

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

from homelearn.audit import audit
from homelearn.freeze import check_seal, seal
from homelearn.generate import generate
from homelearn.loop import Experiment, run
from homelearn.prepare import prepare
from homelearn.reports.contrasts import compare_features, explain
from homelearn.reports.service import analyze, matched_panel
from homelearn.runtime import ROOT, read
from homelearn.storage import settings
from homelearn.studies.challenge import challenge
from homelearn.studies.feature_test import ablate
from homelearn.studies.runner import experiment, results_at
from homelearn.studies.summary import summarize
from homelearn.studies.windows import Design

AREAS = (
    "agent",
    "models",
    "features",
    "service",
    "sandbox",
    "world",
    "studies",
    "audit.py",
    "batch.py",
    "channels.py",
    "contracts.py",
    "freeze.py",
    "generate.py",
    "ingest.py",
    "labels.py",
    "loop.py",
    "observations.py",
    "prepare.py",
    "runtime.py",
    "storage.py",
    "reports/contrasts.py",
    "reports/service.py",
    "holdout.py",
)


def lock(cohort):
    files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "configs").rglob("*.json"))
    files += ["pyproject.toml", "requirements-win-py313.txt"]
    return seal(cohort, AREAS, files)


def complete(cohort, protocol, phase, workers):
    if phase in ("freeze", "all"):
        print("frozen", lock(cohort), flush=True)
    check_seal(cohort)
    if phase in ("data", "all"):
        generate(cohort, workers)
        prepare(cohort, workers)
        print(audit(cohort), flush=True)
    if phase in ("primary", "all"):
        study = Design.load(protocol["primary"])
        experiment(cohort, study, workers)
        summarize(results_at(cohort, study))
        explain(cohort)
    if phase in ("service", "all"):
        limits = []
        for name in protocol["service"]:
            plan = Experiment.load(name)
            run(cohort, plan, workers)
            analyze(cohort, name)
            limits.append(plan.limit)
        matched_panel(cohort, protocol["service"], min(limits))
    if phase in ("other", "all"):
        for arm in protocol["other"]:
            if arm == "features":
                ablate(cohort, workers)
                compare_features(cohort)
            elif arm == "challenge":
                challenge(cohort, workers)
            else:
                raise ValueError(arm)
    if phase in ("secondary", "all"):
        for name in protocol["secondary"]:
            study = Design.load(name)
            experiment(cohort, study, workers)
            summarize(results_at(cohort, study))
    check_seal(cohort)


if __name__ == "__main__":
    protocol = read(ROOT / "configs" / "holdout.json")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "phases",
        nargs="+",
        choices=["freeze", "data", "primary", "secondary", "service", "other", "all"],
    )
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    for phase in args.phases:
        complete(settings(protocol["cohort"]), protocol, phase, args.workers)
