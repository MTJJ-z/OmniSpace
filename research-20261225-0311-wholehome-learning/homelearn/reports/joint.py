"""Shadow decisions using the same first 15 opportunities for start, mode and temperature."""

import argparse
import warnings
from collections import Counter
from dataclasses import dataclass

from homelearn.runtime import configure

if __name__ == "__main__":
    configure()

import numpy as np
import pyarrow.parquet as pq

from homelearn.batch import process, single_writer
from homelearn.contracts import Kind
from homelearn.features.catalog import CORE
from homelearn.freeze import check_seal
from homelearn.models.registry import run
from homelearn.replication.local import indoor5, mode_median
from homelearn.runtime import read, save, signature, source_signature
from homelearn.storage import intact, settings
from homelearn.studies.summary import ratio, table_csv
from homelearn.studies.windows import History

NAMES = ("statistics", "nearby", "forest", "tabpfn")
CUTS = (0.5, 0.8)


@dataclass
class Block:
    x: np.ndarray
    y: np.ndarray
    mode: np.ndarray
    temperature: np.ndarray

    def __post_init__(self):
        if self.x.shape[0] != 15 or self.y.shape != (15,) or not np.isin(self.y, [0, 1]).all():
            raise ValueError("expected 15 decisions")
        for target in (self.mode, self.temperature):
            if not np.array_equal(np.isfinite(target), self.y == 1):
                raise ValueError("expected conditional targets")


def predict(data, query, starts):
    positive = data.y == 1
    mode = data.mode[positive]
    temp = data.temperature[positive]
    t = data.x[positive, 0]
    p = indoor5(data.x[:, 0], data.y, query[:, 0], binary=True)
    for name in NAMES:
        probability = p if name == "nearby" else starts["mean" if name == "statistics" else name]
        record = {
            "model": name,
            "p": [float(v) for v in probability],
            "mode": None,
            "target": None,
            "fallback": [],
        }
        if not len(mode):
            record["fallback"] = ["no_start_history"]
            yield record
            continue
        if name == "statistics":
            heat = np.full(len(query), mode.mean())
            prediction = np.full(len(query), np.median(temp))
        elif name == "nearby":
            heat = mode_median(t, mode, mode, query[:, 0])
            prediction = mode_median(t, temp, mode, query[:, 0])
        else:
            selected = run(name, data.x[positive], mode, query, Kind.CLF)
            chosen = run(name, data.x[positive], temp, query, Kind.REG)
            heat, prediction = selected.values, chosen.values
            record["fallback"] = [
                k + "." + v for k, v in (("mode", selected.fallback), ("target", chosen.fallback)) if v
            ]
        record["mode"] = (heat >= 0.5).astype(int).tolist()
        record["target"] = np.floor(np.clip(prediction, 16, 30) + 0.5).astype(int).tolist()
        yield record


def evaluate(record, actual, cut):
    demand = np.asarray(actual["start"], dtype=bool)
    p = np.asarray(record["p"])
    if p.shape != demand.shape or not np.isfinite(p).all() or np.any((p < 0) | (p > 1)):
        raise ValueError("invalid start forecast")
    action = (p >= cut) & (record["target"] is not None)
    hits = np.zeros_like(demand)
    wrong_mode = np.zeros_like(demand)
    if record["target"] is not None:
        correct_mode = np.asarray(record["mode"]) == np.asarray(actual["mode"], dtype=float)
        close = np.abs(np.asarray(record["target"]) - np.asarray(actual["setpoint"], dtype=float)) <= 1
        hits = action & demand & correct_mode & close
        wrong_mode = action & demand & ~correct_mode
    return {
        "opportunities": len(demand),
        "demand": int(demand.sum()),
        "actions": int(action.sum()),
        "unwanted": int((action & ~demand).sum()),
        "hits": int(hits.sum()),
        "wrong_mode": int(wrong_mode.sum()),
        "wrong_temperature": int((action & demand & ~hits & ~wrong_mode).sum()),
    }


def one(job):
    cohort, key, uid = job
    base = cohort.path / "exploratory" / "joint"
    marker = base / "homes" / (key + ".json")
    if marker.exists():
        data = read(marker)
        if data["id"] == uid and data["digest"] == signature(data["record"]):
            return data["record"]
    main = cohort.path / "studies" / "main"
    if not intact(main, read(main / "manifests" / (key + ".json"))["files"]) or not intact(
        cohort.path, read(cohort.path / "examples" / (key + ".json"))["files"]
    ):
        raise ValueError("unverified household")
    records = pq.read_table(main / "forecasts" / (key + ".parquet"), use_threads=False).to_pylist()
    start = {r["model"]: r for r in records if r["task"] == "start"}
    panel = History.load(cohort.path / "examples" / (key + ".parquet"))
    data = panel.data
    history, future = np.split(np.flatnonzero(np.isfinite(data["start"]))[:29], [15])
    if len(future) != 14 or max(data["start_ready"][history]) >= data["tick"][future[0]]:
        raise ValueError("incomplete or overlapping test block")
    for r in start.values():
        if (history.tolist(), future.tolist()) != (r["train_days"], r["test_days"]):
            raise ValueError("start block changed")
    inputs = panel.matrix(CORE)
    block = Block(inputs[history], *(data[field][history] for field in ["start", "mode", "setpoint"]))
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        output = list(predict(block, inputs[future], {k: v["prediction"] for k, v in start.items()}))
    actual = {
        k: [None if not np.isfinite(v) else int(v) for v in data[k][future]]
        for k in ("start", "mode", "setpoint")
    }
    record = {
        "home": key,
        "train_days": history.tolist(),
        "test_days": future.tolist(),
        "starts": int(block.y.sum()),
        "actual": actual,
        "predictions": output,
        "warnings": sorted(set(str(e.message)[:130] for e in w)),
    }
    save(marker, {"id": uid, "digest": signature(record), "record": record})
    return record


def summary(records):
    cells = []
    for cut in CUTS:
        for model in NAMES:
            for group in ("all", "always_start", "some_negative"):
                events = Counter()
                homes = 0
                for row in records:
                    if group != "all" and (row["starts"] == 15) != (group == "always_start"):
                        continue
                    forecast = next(f for f in row["predictions"] if f["model"] == model)
                    events.update(evaluate(forecast, row["actual"], cut))
                    homes += 1
                a = events["actions"]
                if a != sum(events[k] for k in ("hits", "wrong_temperature", "wrong_mode", "unwanted")):
                    raise ValueError("inconsistent joint actions")
                cells.append(
                    {
                        "cut": cut,
                        "group": group,
                        "method": model,
                        "homes": homes,
                        **events,
                        "precision": ratio(events["hits"], a),
                        "coverage": ratio(events["hits"], events["demand"]),
                        "false_start": ratio(events["unwanted"], a),
                    }
                )
    return cells


def study(cohort, workers):
    if cohort.partition == "blind":
        check_seal(cohort)
    base = cohort.path / "exploratory" / "joint"
    main = cohort.path / "studies" / "main"
    keys = read(main / "definition.json")["panel"]
    settings = {
        "examples": read(cohort.path / "examples.json")["content"],
        "source": source_signature(
            "reports/joint.py",
            "replication/local.py",
            "models",
            "studies/windows.py",
            "features/catalog.py",
        ),
        "starts": read(main / "finished.json")["forecasts"],
        "cuts": list(CUTS),
        "methods": list(NAMES),
    }
    uid = signature(settings)
    with single_writer(base):
        path = base / "definition.json"
        if path.is_file() and read(path) != settings:
            raise ValueError("different joint design")
        save(path, settings)
        jobs = ((cohort, key, uid) for key in keys)
        records = list(process(one, jobs, workers))
        cells = summary(records)
        hist = Counter(r["starts"] for r in records)
        result = {
            "id": uid,
            "homes": len(records),
            "activation_histogram": dict(hist),
            "warned_homes": sum(bool(r["warnings"]) for r in records),
            "metrics": cells,
            "predictions": signature([signature(r) for r in records]),
        }
        save(base / "summary.json", result)
        table_csv(base / "metrics.csv", cells)
        print(cohort.name, "15 decision days", hist, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cohorts", nargs="+")
    cli.add_argument("--workers", type=int, default=2)
    args = cli.parse_args()
    for c in args.cohorts:
        study(settings(c), args.workers)
