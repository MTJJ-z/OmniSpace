"""Ablations across manual, local language-model and sealed diagnostic features."""

import argparse

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

import pyarrow as pa
import pyarrow.parquet as pq

from homelearn.batch import process, single_writer
from homelearn.features.formula import Recipe
from homelearn.models.weights import V2
from homelearn.prepare import path_at
from homelearn.runtime import ROOT, digest, environment, read, save, signature, source_signature
from homelearn.storage import intact, inventory, parquet, settings
from homelearn.studies.evaluate import fit
from homelearn.studies.runner import SOURCES
from homelearn.studies.summary import summarize
from homelearn.studies.windows import SETS, Design, History

FEATURE_PLAN = ROOT / "configs" / "features.json"
FEATURE_BOOK = ROOT / "configs" / "recipes.json"
EVAL_SOURCES = (*SOURCES, "features/formula.py", "studies/feature_test.py")


def inputs_for(book, task):
    base = {k: Recipe(SETS[k]) for k in ("minimal", "core", "rich")}
    return {**base, **{k: Recipe.load(v) for k, v in book["tasks"][task].items()}}


def privileged(base, key, task):
    # Positive control for this study only. No actual future action or realized target as an input.
    field = {"start": "activation", "setpoint": "preferred"}[task]
    data = pq.read_table(base / "sealed" / key / "outcomes.parquet", columns=[field], use_threads=False)
    return data[field].to_numpy().astype(float).reshape(-1, 1)


def one(job):
    cohort, index, uid, design, arms, book = job
    key = cohort.key(index)
    base = cohort.path / "studies" / design.name
    path = base / "forecasts" / (key + ".parquet")
    marker = base / "manifests" / (key + ".json")
    if marker.exists():
        rec = read(marker)
        if rec["id"] == uid and intact(base, rec["files"]):
            return rec
    if not intact(cohort.path, read(path_at(cohort, index).with_suffix(".json"))["files"]):
        raise ValueError(f"damaged example file {key}")
    panel = History.load(path_at(cohort, index))
    rows = []
    for window in panel.windows(design):
        menus = inputs_for(book, window.task)
        computed = {}
        for arm in arms:
            if arm == "oracle":
                matrix = privileged(cohort.path, key, window.task)
                fingerprint = ("oracle",)
            else:
                recipe = menus[arm]
                matrix = recipe.matrix(panel.data)
                fingerprint = recipe.names
            for model in design.predictors:
                k = (model, fingerprint)
                if k not in computed:
                    computed[k] = fit(panel, window, model, arm, matrix)
                rows.append({"home": key, **computed[k], "features": arm})
    if not rows:
        raise RuntimeError(f"not enough cases for {key}")
    parquet(path, pa.Table.from_pylist(rows))
    record = {
        "home": key,
        "id": uid,
        "rows": len(rows),
        "warnings": sum(bool(r["warning"]) for r in rows),
        "files": inventory(base, [path]),
    }
    save(marker, record)
    return record


def ablate(cohort, workers=2):
    if cohort.partition == "blind":
        from homelearn.freeze import check_seal

        check_seal(cohort)
    protocol = read(FEATURE_PLAN)
    examples = read(cohort.path / "examples.json")
    book = read(FEATURE_BOOK)
    if book["pilot"] == examples["content"]:
        raise ValueError("do not evaluate on feature-screening households")
    design = Design(**{**protocol, "inputs": ["core"]})
    panel = design.indices(cohort)
    base = cohort.path / "studies" / design.name
    source = source_signature(*EVAL_SOURCES)
    definition = {
        "experiment": protocol,
        "cohort": cohort.info(),
        "source": source,
        "data": examples["content"],
        "panel": [cohort.key(i) for i in panel],
        "book": digest(FEATURE_BOOK),
        "weights": {k: v.sha256 for k, v in V2.items()},
    }
    uid = signature(definition)
    with single_writer(base):
        identity = base / "definition.json"
        if identity.exists() and read(identity) != definition:
            raise RuntimeError("study protocol changed")
        save(identity, definition)
        jobs = ((cohort, i, uid, design, protocol["inputs"], book) for i in panel)
        records = list(process(one, jobs, workers))
        if source_signature(*EVAL_SOURCES) != source:
            raise RuntimeError("feature evaluation changed during run")
        save(
            base / "finished.json",
            {
                "id": uid,
                "environment": environment(),
                "forecasts": signature([r["files"] for r in records]),
                "rows": sum(r["rows"] for r in records),
                "warnings": sum(r["warnings"] for r in records),
            },
        )
    return summarize(base)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    ablate(settings(args.cohort), args.workers)
