"""Post-hoc paired ablation using all public channels at the same decision time as the five-feature model."""

import argparse
from collections import defaultdict

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from homelearn.batch import process, single_writer
from homelearn.contracts import AC
from homelearn.features.catalog import CORE, RAW
from homelearn.freeze import check_seal
from homelearn.observations import Timeline
from homelearn.runtime import environment, read, save, seed_for, signature, source_signature
from homelearn.storage import Public, intact, inventory, parquet, settings
from homelearn.studies.evaluate import fit
from homelearn.studies.feature_test import EVAL_SOURCES
from homelearn.studies.summary import forecasts, paired, summarize, table_csv
from homelearn.studies.windows import Design, History

SOURCES = (*EVAL_SOURCES, "observations.py", "storage.py", "reports/breadth.py")
CONTROLS = ("core", "minimal", "rich", "checked", "checked_novel")
# These temperatures and RH are already present verbatim in CORE.
DIRECT = {"indoor": "bedroom.air.temp", "outdoor": RAW["outdoor"][0], "humidity": RAW["humidity"][0]}


def all_observed(data, panel, days):
    """Retain the five original columns and append other installed fields known by each cutoff."""
    core = panel.matrix(CORE)
    as_of = data.snapshot(panel.data["tick"][days])
    for name, channel in DIRECT.items():
        if not np.allclose(core[days, CORE.index(name)], as_of.latest(channel), equal_nan=True):
            raise ValueError("direct sensor inputs changed")
    if not np.all(as_of.latest(AC + ".on", ttl=0) == 0):
        raise ValueError("not a verified off-to-on opportunity")
    added = sorted(set(data.schema) - set(DIRECT.values()))
    wide = np.full((len(core), len(added)), np.nan)
    for column, channel in enumerate(added):
        wide[days, column] = as_of.latest(channel)
    return np.column_stack((core, wide))


def complete_days(history, design):
    windows = list(history.windows(design))
    if len(windows) != len(design.tasks):
        raise ValueError("missing evaluation window")
    days = np.unique(np.concatenate([np.r_[w.train, w.future] for w in windows]))
    return windows, days


def one(job):
    cohort, index, uid, design = job
    key = cohort.key(index)
    base = cohort.path / "studies" / "breadth"
    part = base / "manifests" / (key + ".json")
    if part.exists():
        saved = read(part)
        if saved["id"] == uid and intact(base, saved["files"]):
            return saved
    feature = cohort.path / "studies" / "features"
    for root, folder in ((cohort.path, "generation"), (cohort.path, "examples"), (feature, "manifests")):
        if not intact(root, read(root / folder / part.name)["files"]):
            raise ValueError("inputs changed for " + key)
    history = History.load(cohort.path / "examples" / (key + ".parquet"))
    windows, days = complete_days(history, design)
    public = Public.for_home(cohort, index)
    data = Timeline.load(public)
    matrix = all_observed(data, history, days)
    columns = sorted(data.schema)
    del data
    rows = pq.read_table(
        feature / "forecasts" / (key + ".parquet"),
        filters=[("features", "in", list(CONTROLS))],
        use_threads=False,
    ).to_pylist()
    if len(rows) != len(CONTROLS) * len(windows) * len(design.predictors):
        raise ValueError("reference incomplete")
    for w in windows:
        for model in design.predictors:
            rows.append({"home": key, **fit(history, w, model, "whole", matrix)})
    dest = base / "forecasts" / (key + ".parquet")
    parquet(dest, pa.Table.from_pylist(rows))
    marker = {
        "id": uid,
        "rows": len(rows),
        "files": inventory(base, [dest]),
        "channels": columns,
        "warnings": sum(bool(v["warning"]) for v in rows),
    }
    save(part, marker)
    return marker


def compare(base):
    meta, result = read(base / "definition.json"), read(base / "finished.json")
    groups = defaultdict(list)
    for (task, _, arm, model), rec in forecasts(base, meta, result):
        groups[(task, model, arm)].append(rec)
    rows = []
    for (task, model, arm), group in sorted(groups.items()):
        control = groups[(task, model, "core")]
        if not group or len(group) != len(meta["panel"]):
            raise ValueError("unpaired study")
        paired_loss = paired(control, group, seed_for("breadth", task))
        rows.append(
            {
                "task": task,
                "model": model,
                "features": arm,
                "homes": len(group),
                "fitted": sum(not r.fallback for r in group),
                "loss": paired_loss["proposal_loss"],
                "core": paired_loss["control_loss"],
                "delta": paired_loss["delta"],
                "lower": paired_loss["ci"][0],
                "upper": paired_loss["ci"][1],
                "win": paired_loss["win"],
            }
        )
    save(base / "contrasts.json", {"id": result["id"], "contrasts": rows})
    table_csv(base / "contrasts.csv", rows)
    return rows


def study(cohort, workers):
    if cohort.partition == "blind":
        check_seal(cohort)
    feature = cohort.path / "studies" / "features"
    original = read(feature / "definition.json")
    completed = read(feature / "finished.json")
    if signature(original) != completed["id"] or original["source"] != source_signature(*EVAL_SOURCES):
        raise ValueError("reference not current")
    design = Design(**{**original["experiment"], "inputs": ["core"]})
    panel = design.indices(cohort)
    if original["panel"] != [cohort.key(i) for i in panel]:
        raise ValueError("unexpected sample selection")
    source = source_signature(*SOURCES)
    definition = {
        "source": source,
        "reference": completed["forecasts"],
        "cohort": cohort.info(),
        "data": original["data"],
        "panel": original["panel"],
        "weights": original["weights"],
        "experiment": {**original["experiment"], "name": "breadth", "inputs": [*CONTROLS, "whole"]},
        "analysis": "exploratory, same household and target dates as features; no sealed inputs",
    }
    uid = signature(definition)
    base = cohort.path / "studies" / "breadth"
    with single_writer(base):
        path = base / "definition.json"
        if path.exists() and read(path) != definition:
            raise ValueError("different breadth design")
        save(path, definition)
        print(cohort.name, uid[:12], flush=True)
        records = list(process(one, [(cohort, i, uid, design) for i in panel], workers))
        if source_signature(*SOURCES) != source:
            raise ValueError("code changed while running")
        widths = [len(r["channels"]) for r in records]
        save(
            base / "finished.json",
            {
                "id": uid,
                "forecasts": signature([r["files"] for r in records]),
                "rows": sum(r["rows"] for r in records),
                "warnings": sum(r["warnings"] for r in records),
                "installed": [min(widths), max(widths)],
                "observables": sorted(set().union(*(set(r["channels"]) for r in records))),
                "environment": environment(),
            },
        )
        summarize(base)
        compare(base)
    if cohort.partition == "blind":
        check_seal(cohort)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+", choices=["year", "blind"])
    cli.add_argument("--workers", type=int, default=2)
    args = cli.parse_args()
    for name in args.cohorts:
        study(settings(name), args.workers)
