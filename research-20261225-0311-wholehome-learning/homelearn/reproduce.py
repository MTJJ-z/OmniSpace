"""Local synthetic replay. Downloads are separate, explicit steps; no devices or cloud APIs."""

import argparse
from dataclasses import replace

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

from homelearn import holdout, loop
from homelearn.audit import audit
from homelearn.generate import generate
from homelearn.models.weights import V2
from homelearn.prepare import prepare
from homelearn.replication import report
from homelearn.replication import run as replication
from homelearn.reports import (
    alerts,
    branches,
    breadth,
    channels,
    contrasts,
    expand,
    integrity,
    joint,
    outcomes,
    personalization,
    service,
    shift,
    startup,
    supplement,
)
from homelearn.runtime import ROOT, Cohort, read
from homelearn.storage import settings
from homelearn.studies import challenge, feature_test, runner, summary
from homelearn.studies.windows import Design
from homelearn.view import build


def materialize(cohort, workers):
    generate(cohort, workers)
    prepare(cohort, workers)
    print(audit(cohort), flush=True)
    channels.audit_channels(cohort)


def demo(workers, use_pfn=False):
    """Small end-to-end test of consent, not evidence for choosing a model."""
    group = Cohort("demo", 12, 365, 308792)
    materialize(group, workers)
    models = ["mean", "median", "linear", "forest"]
    policies = ["statistics"]
    if use_pfn:
        models.append("tabpfn")
        policies.append("tabpfn")
    design = replace(
        Design.load("main"), name="demo-pfn" if use_pfn else "demo", limit=group.homes, predictors=models
    )
    runner.experiment(group, design, workers)
    baseline = summary.summarize(runner.results_at(group, design))
    for v in baseline["metrics"]:
        if v["task"] in ("start", "setpoint"):
            print(v["task"], v["model"], "loss", round(v["loss"], 4), flush=True)
    for name in policies:
        plan = loop.Experiment.load(name)
        loop.run(group, plan, workers)
        result = service.analyze(group, name)
        counts = result["counts"]
        if not counts["exposed"] or not counts["adopted"] or not counts.get("actions"):
            raise RuntimeError("demo did not reach an approved automation")
        print(name, "version history", plan.path(group) / "registry.sqlite", flush=True)
    print("Demo results", group.path, flush=True)


def check_weights():
    for artifact in V2.values():
        artifact.checked()


def primary(workers):
    check_weights()
    for name in ("smoke", "pilot", "growth", "year"):
        materialize(settings(name), workers)
    reference = settings("year")
    protocol = read(ROOT / "configs" / "holdout.json")
    for name in (protocol["primary"], *protocol["secondary"]):
        plan = Design.load(name)
        runner.experiment(reference, plan, workers)
        summary.summarize(runner.results_at(reference, plan))
    feature_test.ablate(reference, workers)
    challenge.challenge(reference, workers)
    contrasts.explain(reference)
    contrasts.compare_features(reference)
    limits = []
    for name in protocol["service"]:
        item = loop.Experiment.load(name)
        limits.append(item.limit)
        loop.run(reference, item, workers)
        service.analyze(reference, name)
    service.matched_panel(reference, protocol["service"], min(limits))
    blind = settings(protocol["cohort"])
    holdout.complete(blind, protocol, "all", workers)
    channels.audit_channels(blind)


def additional(groups, workers):
    check_weights()
    replication.start(workers, "all")
    for cohort in groups:
        report.report(cohort)
        supplement.supplement(cohort)
        expand.expand(cohort, expand.EXTEND, workers)
        outcomes.analyze(cohort)
        startup.experiment(cohort, workers)
        joint.study(cohort, workers)
        breadth.study(cohort, workers)
        personalization.study(cohort)
        shift.study(cohort)
        alerts.study(cohort)
        branches.study(cohort)


def render(groups, workers):
    for cohort in groups:
        build.export_homes(cohort, workers)
    build.assemble(groups, complete=True, standalone=3)


def validate_all(groups):
    replicas, _, _ = replication.protocol()
    for cohort in [*groups, *replicas]:
        integrity.check(cohort, "all")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "stage", choices=["demo", "preflight", "primary", "additional", "render", "verify", "all"]
    )
    cli.add_argument("--workers", type=int, default=2, choices=range(1, 13))
    cli.add_argument(
        "--with-tabpfn", action="store_true", help="Include pinned local TabPFN weights in the demo"
    )
    args = cli.parse_args()
    if args.stage == "demo":
        if args.with_tabpfn:
            check_weights()
        demo(args.workers, args.with_tabpfn)
        return
    if args.with_tabpfn:
        cli.error("--with-tabpfn only applies to demo")
    groups = [settings("year"), settings("blind")]
    if args.stage in ("preflight", "primary", "additional", "all"):
        for cohort in (groups[1], *replication.protocol()[0]):
            print(cohort.name, integrity.verify_protocol(cohort), flush=True)
    if args.stage == "preflight":
        return
    if args.stage in ("primary", "all"):
        primary(args.workers)
    if args.stage in ("additional", "all"):
        additional(groups, args.workers)
    if args.stage in ("render", "all"):
        render(groups, args.workers)
    if args.stage in ("verify", "all"):
        validate_all(groups)


if __name__ == "__main__":
    main()
