"""Re-read saved artifacts, compare hashes and re-score predictions without model inference."""

import argparse
import math
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing

import pyarrow.parquet as pq

from homelearn import loop, prepare
from homelearn.freeze import check_seal, fingerprint
from homelearn.generate import generation_id
from homelearn.replication.run import protocol
from homelearn.reports import alerts, branches, breadth, joint, personalization, shift
from homelearn.reports.startup import variants
from homelearn.runtime import ROOT, read, save, signature, source_signature
from homelearn.sandbox.verify import validate
from homelearn.service.types import Gate
from homelearn.storage import intact, settings
from homelearn.studies import challenge, feature_test, runner
from homelearn.view.pack import SITE, packet_identity

LOCKS = {
    "blind": "holdout-lock",
    "repeat-standard": "repeat-standard-lock",
    "repeat-alternate": "repeat-alternate-lock",
}


def ensure(ok, description):
    if not ok:
        raise ValueError(description)


def verify_protocol(cohort):
    lock = ROOT / "evidence" / (LOCKS[cohort.name] + ".json")
    expected = read(lock)
    current = fingerprint(cohort, expected["areas"], expected["files"])
    ensure(current == expected, f"source or configuration differs from {lock.name}")
    return signature(expected)


def inputs(cohort):
    base = cohort.path
    data = read(base / "dataset.json")
    examples = read(base / "examples.json")
    audit = read(base / "audit.json")
    channels = read(base / "channels.json")
    if cohort.partition == "blind":
        ensure(check_seal(cohort) == verify_protocol(cohort), "pre-run lock changed")
    ensure(data["config"] == examples["config"] == cohort.info(), "cohort mismatch")
    ensure(data["id"] == generation_id(cohort), "generator changed")
    ensure(data["content"] == examples["dataset"] == channels["data"], "dataset mismatch")
    ensure(
        examples["id"] == signature((source_signature(*prepare.SOURCES), data["content"])),
        "example source changed",
    )
    ensure(audit["unique_days"] == audit["joined"] == cohort.days * cohort.homes, "household days")
    ensure(not any(v for k, v in audit.items() if k.startswith(("bad", "wrong"))), "labels")
    counts = Counter()
    file_count = 0
    for name, metadata in (("generation", data), ("examples", examples)):
        hashes = []
        for i in range(cohort.homes):
            key = cohort.key(i)
            record = read(base / name / (key + ".json"))
            ensure(
                record["id"] == metadata["id"] and intact(base, record["files"]), f"damaged {name} {key}"
            )
            hashes.append(signature(record["files"]))
            file_count += len(record["files"])
            if name == "generation":
                counts.update(record["counts"])
        ensure(signature(hashes) == metadata["content"], "inconsistent source hashes")
    ensure(dict(counts) == data["totals"], "wrong data totals")
    return {
        "dataset": data["content"],
        "examples": examples["content"],
        "files": file_count,
        "days": audit["joined"],
    }


def check_forecast(r, table):
    task = r["task"]
    past, tests = r["train_days"], r["test_days"]
    ensure(
        len(past) == r["n"]
        and len(tests) == 14
        and past + tests == sorted(set(past + tests))
        and past[0] >= 0,
        "non-chronological block",
    )
    clock = "end_ready" if task in ("duration", "reach") else "start_ready"
    ensure(
        all(
            table["tick"][d] < table[clock][d] < table["tick"][tests[0]] and table[task][d] is not None
            for d in past
        ),
        "training leaks past cutoff",
    )
    truth = [table[task][d] for d in tests]
    ensure(truth == r["actual"] and not any(a is None for a in truth), "test label")
    predictions = r["prediction"]
    low, high = (0, 1) if task in ("start", "mode") else (16, 30) if task == "setpoint" else (0, 1440)
    ensure(all(low <= x <= high for x in predictions), "prediction bounds")
    pairs = list(zip(truth, predictions, strict=True))
    if task in ("start", "mode"):
        loss = sum((a - p) ** 2 for a, p in pairs) / len(pairs)
        hits = sum((p >= 0.5) == a for a, p in pairs)
    else:
        loss = sum(abs(a - p) for a, p in pairs) / len(pairs)
        hits = sum(abs(a - p) <= (1 if task == "setpoint" else 10) for a, p in pairs)
    ensure(math.isclose(loss, r["loss"], abs_tol=1e-10), "incorrect loss")
    ensure(math.isclose(hits / len(pairs), r["accuracy"], abs_tol=1e-10), "incorrect tolerance")
    return loss


def study(cohort, name):
    base = cohort.path / "studies" / name
    meta = read(base / "definition.json")
    finished = read(base / "finished.json")
    report = read(base / "summary.json")
    ensure(signature(meta) == finished["id"] == report["id"], "inconsistent experiment")
    code = {
        "challenge": challenge.AREAS,
        "features": feature_test.EVAL_SOURCES,
        "breadth": breadth.SOURCES,
    }.get(name, runner.SOURCES)
    ensure(meta["source"] == source_signature(*code), "experiment code changed")
    if name == "breadth":
        reference = read(base.parent / "features" / "finished.json")
        ensure(meta["reference"] == reference["forecasts"], "wrong reference panel")
        ensure(
            set(finished["observables"]) == set(read(cohort.path / "dataset.json")["channels"]),
            "whole-home panel missed channels",
        )
    expected = meta.get("examples", meta.get("data"))
    ensure(expected == read(cohort.path / "examples.json")["content"], "wrong task partition")
    hashes = []
    warnings = Counter()
    losses = defaultdict(list)
    rows, forecasts, calls = 0, 0, 0
    for home in meta["panel"]:
        marker = read(base / "manifests" / (home + ".json"))
        ensure(
            marker["id"] == finished["id"] and intact(base, marker["files"]), f"corrupt {name}/{home}"
        )
        hashes.append(signature(marker) if name == "challenge" else marker["files"])
        table = pq.read_table(
            cohort.path / "examples" / (home + ".parquet"),
            columns=[
                "tick",
                "start_ready",
                "end_ready",
                "mode",
                "start",
                "setpoint",
                "duration",
                "reach",
            ],
            use_threads=False,
        ).to_pydict()
        predictions = pq.read_table(
            base / "forecasts" / (home + ".parquet"), use_threads=False
        ).to_pylist()
        ensure(len(predictions) == marker["rows"], "lost records")
        seen = set()
        timings = {}
        for r in predictions:
            ensure(r["home"] == home, "wrong household")
            key = (r.get("group", ""), r["task"], r["n"], r["model"], r["features"])
            ensure(key not in seen, "duplicate model record")
            if r["warning"]:
                warnings[r["model"] + "/" + r["warning"]] += 1
            shared = key[:3]
            ensure(timings.setdefault(shared, r["test_days"]) == r["test_days"], "unpaired evaluation")
            seen.add(key)
            losses[key].append(check_forecast(r, table))
            rows += 1
            forecasts += len(r["actual"])
            calls += int(r["model"] == "tabpfn" and not r["fallback"])
    ensure(
        signature(hashes) == finished["results" if name == "challenge" else "forecasts"],
        "forecast set changed",
    )
    ensure(len(losses) == len(report["metrics"]), "mismatched metric counts")
    for r in report["metrics"]:
        key = (
            r.get("group", ""),
            r["task"],
            r.get("n", 15),
            r["model"],
            r.get("features", r.get("arm")),
        )
        values = losses[key]
        ensure(
            len(values) == r["homes"]
            and math.isclose(sum(values) / len(values), r["loss"], abs_tol=1e-10),
            "group loss mismatch",
        )
    ensure(
        rows == finished.get("rows", rows)
        and sum(warnings.values()) == finished.get("warnings", sum(warnings.values())),
        "summary count",
    )
    return {
        "id": finished["id"],
        "rows": rows,
        "forecasts": forecasts,
        "warning_rows": dict(warnings),
        "tabpfn_outputs_without_fallback": calls,
    }


def loop_check(cohort, name):
    base = cohort.path / "loops" / name
    definition = read(base / "definition.json")
    finished = read(base / "finished.json")
    summary = read(base / "summary.json")
    ensure(definition["source"] == source_signature(*loop.SOURCES), "service changed")
    ensure(definition["examples"] == read(cohort.path / "examples.json")["content"], "wrong daily data")
    ensure(finished["id"] == signature(definition) == summary["id"], "service input mismatch")
    gate = Gate(**definition["plan"]["gate"])
    pieces = []
    totals = Counter()
    warnings = Counter()
    for home in definition["panel"]:
        report = read(base / "reports" / (home + ".json"))
        ensure(report["id"] == finished["id"] and intact(base, report["files"]), "damaged trace")
        pieces.append(signature(report))
        totals.update(report["counts"])
        warnings.update(report["warnings"])
        trace = loop.read_trace(base, home)
        temp = pq.read_table(
            cohort.path / "examples" / (home + ".parquet"), columns=["indoor"], use_threads=False
        )["indoor"].to_numpy()
        _, offers = validate(trace["days"], trace["journal"], gate, temp)
        ensure(
            home == trace["home"] and len(offers) == report["counts"]["exposed"], "wrong consent history"
        )
    ensure(signature(pieces) == finished["result"], "trace set changed")
    for k, v in totals.items():
        ensure(math.isclose(v, summary["counts"][k], abs_tol=1e-8), "service mismatch")
    with closing(sqlite3.connect((base / "registry.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        ensure(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "damaged registry")
        for table, field in (("homes", "homes"), ("versions", "adopted")):
            ensure(
                db.execute("SELECT count(*) FROM " + table).fetchone()[0] == totals[field],
                "registry count",
            )
    return {
        "id": finished["id"],
        "households": totals["homes"],
        "days": totals["days"],
        "offers": totals["exposed"],
        "actions": totals["actions"],
        "warnings": dict(warnings),
    }


def check_joint(cohort):
    base = cohort.path / "exploratory" / "joint"
    meta = read(base / "definition.json")
    stats = read(base / "summary.json")
    ensure(stats["id"] == signature(meta), "wrong shared window study")
    ensure(meta["examples"] == read(cohort.path / "examples.json")["content"], "shared window dataset")
    ensure(
        meta["starts"] == read(cohort.path / "studies" / "main" / "finished.json")["forecasts"],
        "shared window start scores",
    )
    rows = []
    panel = read(cohort.path / "studies" / "main" / "definition.json")["panel"]
    for key in panel:
        marker = read(base / "homes" / (key + ".json"))
        row = marker["record"]
        ensure(
            marker["id"] == stats["id"] and marker["digest"] == signature(row), "joint forecast modified"
        )
        ensure([r["model"] for r in row["predictions"]] == meta["methods"], "missing method")
        src = pq.read_table(
            cohort.path / "examples" / (key + ".parquet"),
            columns=["day", "start", "mode", "setpoint"],
            use_threads=False,
        ).to_pydict()
        dates = [d for d in src["day"] if src["start"][d] is not None][:29]
        ensure(
            dates == row["train_days"] + row["test_days"] and len(row["train_days"]) == 15,
            "incorrect shared dates",
        )
        for field in ("start", "mode", "setpoint"):
            ensure(row["actual"][field] == [src[field][d] for d in dates[15:]], "changed labels")
        ensure(row["starts"] == sum(src["start"][d] for d in dates[:15]), "prior starts")
        rows.append(row)
    ensure(signature([signature(r) for r in rows]) == stats["predictions"], "joint forecast index")
    ensure(joint.summary(rows) == stats["metrics"], "incorrect joint metrics")
    return {"id": stats["id"], "forecasts": stats["predictions"], "homes": len(rows)}


def explorer(cohort):
    base = cohort.path / "viewer"
    bank = read(base / "bank.json")
    sources = read(cohort.path / "exploratory" / "expanded.json")["sources"]
    ensure(bank["sources"] == sources and bank["id"] == packet_identity(cohort, sources), "stale viewer")
    files = []
    for i in range(cohort.homes):
        key = cohort.key(i)
        part = read(base / (key + ".json"))
        ensure(
            part["id"] == bank["id"] and bank["homes"][key] == part["plans"], "stale household packet"
        )
        ensure(intact(SITE / "data" / cohort.name, part["files"]), "corrupt browser packet")
        ensure(part["plans"].keys() == sources.keys(), "missing action plan")
        files.append(part["files"])
    ensure(signature(files) == bank["content"], "viewer hash mismatch")
    return {"households": len(files), "packets": 2 * len(files), "digest": bank["content"]}


def offline(cohort):
    results = {"inputs": inputs(cohort), "studies": {}}
    if cohort.name in ("year", "blind"):
        results["population"] = personalization.study(cohort, verify=True)
        results["preference_change"] = shift.study(cohort, verify=True)
        results["alerts"] = alerts.study(cohort, verify=True)
    names = (
        ("main", "curves", "matched", "width", "features", "challenge", "breadth")
        if cohort.name in ("year", "blind")
        else ("replicate",)
    )
    for name in names:
        result = study(cohort, name)
        results["studies"][name] = result
        print(
            cohort.name,
            name,
            result["forecasts"],
            "rechecked forecast values",
            result["warning_rows"],
            flush=True,
        )
    return results


def check(cohort, phase):
    base = cohort.path
    target = base / "verified"
    if phase in ("offline", "all"):
        save(target / "offline.json", offline(cohort))
    if phase in ("joint", "all") and cohort.name in ("year", "blind"):
        save(
            target / "joint.json",
            {**check_joint(cohort), "branches": branches.study(cohort, verify=True)},
        )
        print(cohort.name, "shared 15-opportunity trial verified", flush=True)
    if phase in ("service", "all") and cohort.name in ("year", "blind"):
        plans = read(base / "exploratory" / "expanded.json")["sources"]
        loops = {}
        for name in sorted(set(plans) | set(plans.values()) | {p.name for p in variants()}):
            loops[name] = loop_check(cohort, name)
            print(cohort.name, name, loops[name]["days"], "rechecked service days", flush=True)
        save(target / "service.json", loops)
    if phase in ("viewer", "all") and cohort.name in ("year", "blind"):
        save(target / "viewer.json", explorer(cohort))
        print(cohort.name, "browser packets verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("all", "offline", "service", "viewer", "joint"))
    groups = {g.name: g for g in protocol()[0]}
    groups.update({name: settings(name) for name in ("year", "blind")})
    parser.add_argument("cohorts", nargs="+", choices=groups)
    args = parser.parse_args()
    for name in args.cohorts:
        check(groups[name], args.phase)
