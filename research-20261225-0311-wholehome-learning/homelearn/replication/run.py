"""A separate frozen confirmation protocol, with fresh households from both original simulators."""

import argparse

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

from homelearn.audit import audit
from homelearn.freeze import check_seal, seal
from homelearn.generate import generate
from homelearn.holdout import AREAS
from homelearn.prepare import prepare
from homelearn.replication.check import recheck
from homelearn.replication.report import report
from homelearn.reports.channels import audit_channels
from homelearn.runtime import ROOT, Cohort, read
from homelearn.studies.runner import experiment, results_at
from homelearn.studies.summary import summarize
from homelearn.studies.windows import Design

PLAN = "replication/protocol.json"


def protocol():
    details = read(ROOT / PLAN)
    return (
        [Cohort(**c) for c in details["cohorts"]],
        Design(**details["experiment"]),
        details["evaluation"],
    )


def lock():
    groups, _, _ = protocol()
    files = [PLAN, "pyproject.toml", "requirements-win-py313.txt"]
    for cohort in groups:
        print(
            cohort.name, seal(cohort, (*AREAS, "replication", "reports/channels.py"), files), flush=True
        )


def start(workers, phase):
    groups, design, evaluation = protocol()
    if phase in ("freeze", "all"):
        lock()
    for cohort in groups:
        check_seal(cohort)
        if phase in ("data", "all"):
            generate(cohort, workers)
            prepare(cohort, workers)
            print(audit(cohort), flush=True)
            audit_channels(cohort)
        if phase in ("forecast", "all"):
            experiment(cohort, design, workers)
            summarize(results_at(cohort, design))
            report(cohort, design.name)
        if phase in ("check", "all"):
            recheck(cohort, design, evaluation["batch_check_homes"], workers)
        check_seal(cohort)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["all", "freeze", "data", "forecast", "check"])
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    start(args.workers, args.phase)
