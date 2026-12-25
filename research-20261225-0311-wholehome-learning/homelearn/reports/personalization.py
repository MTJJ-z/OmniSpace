"""How much does the household's own history add to a fixed temperature-only population reference?"""

import argparse
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from homelearn.contracts import Task
from homelearn.replication.local import indoor5
from homelearn.runtime import ROOT, RUNS, digest, read, save, signature, source_signature
from homelearn.storage import intact, parquet, settings
from homelearn.studies.evaluate import scores
from homelearn.studies.summary import interval, table_csv

PLAN = ROOT / "analysis" / "population.json"


def statistic(values, task):
    values = np.asarray(values, dtype=float)
    return float(np.mean(values) if task == Task.START else np.median(values))


def decidegrees(x):
    if not np.isfinite(x).all() or not np.allclose(x * 10, np.rint(x * 10), atol=1e-4, rtol=0):
        raise ValueError("expected observations on the sensor grid")
    return np.rint(x * 10).astype(int)


class Population:
    def __init__(self, x, y, task, k):
        if not 1 <= k <= len(x) or x.ndim != 1 or x.shape != y.shape or not np.isfinite(y).all():
            raise ValueError("invalid reference")
        self.x = decidegrees(x)
        self.y = y
        self.task = task
        self.k = k
        self.cache = {}

    def forecast(self, x):
        keys = decidegrees(x)
        for value in np.unique(keys):
            if value not in self.cache:
                d = np.abs(self.x - value)
                radius = np.partition(d, self.k - 1)[self.k - 1]
                self.cache[value] = statistic(self.y[d <= radius], self.task)
        return np.array([self.cache[i] for i in keys])


@dataclass
class Block:
    name: str
    train_x: np.ndarray
    train_y: np.ndarray
    query: np.ndarray
    actual: np.ndarray
    tabpfn: np.ndarray


def history(base, home, task, n):
    marker = read(base / "examples" / (home + ".json"))
    if not intact(base, marker["files"]):
        raise ValueError("reference observations changed")
    table = pq.read_table(
        base / "examples" / (home + ".parquet"),
        columns=["indoor", task.value, "tick", "start_ready"],
        use_threads=False,
    )
    y = table[task.value].to_numpy()
    days = np.flatnonzero(np.isfinite(y))[:n]
    if len(days) != n:
        raise ValueError("incomplete home")
    x = table["indoor"].to_numpy()[days]
    return days, x.astype(float), y[days].astype(float), table


def reference(home, cohort, task, plan, matched):
    base = RUNS / home
    data = read(base / "examples.json")
    cfg = data["config"]
    if (
        cfg["homes"] != plan["reference_homes"]
        or (cfg["generator"] == cohort.generator) != matched
        or cfg["seed"] == cohort.seed
        or home == cohort.name
    ):
        raise ValueError("unexpected donor population")
    panel = read(base / "studies" / "replicate" / "definition.json")["panel"]
    if len(set(panel)) != len(panel) or len(panel) != cfg["homes"]:
        raise ValueError("incomplete reference panel")
    bank = []
    for key in panel:
        _, x, y, _ = history(base, key, task, plan["reference_records_per_home"])
        bank.append((x, y))
    train_x, train_y = (np.concatenate(col) for col in zip(*bank, strict=True))
    return Population(train_x, train_y, task, plan["reference_neighbors"])


def target(cohort, key, task):
    base = cohort.path / "studies" / "main"
    if not intact(base, read(base / "manifests" / (key + ".json"))["files"]):
        raise ValueError("main forecast changed")
    rows = pq.read_table(base / "forecasts" / (key + ".parquet"), use_threads=False).to_pylist()
    (r,) = [v for v in rows if v["model"] == "tabpfn" and v["task"] == task.value]
    days, x, y, data = history(cohort.path, key, task, 29)
    if r["train_days"] + r["test_days"] != days.tolist() or r["actual"] != y[15:].tolist():
        raise ValueError("unmatched block")
    if np.max(data["start_ready"].to_numpy()[days[:15]]) >= data["tick"].to_numpy()[days[15]]:
        raise ValueError("future label")
    return Block(key, x[:15], y[:15], x[15:], y[15:], np.asarray(r["prediction"]))


def offset(population, x, y, weight):
    if not len(y) or weight < 0:
        raise ValueError("empty history or negative prior weight")
    return statistic(y - population.forecast(x), population.task) * len(y) / (len(y) + weight)


def compare(population, homes, plan):
    task = population.task
    limits = (0, 1) if task == Task.START else (16, 30)
    corrections = {
        n: [offset(population, h.train_x[-n:], h.train_y[-n:], plan["prior_weight"]) for h in homes]
        for n in plan["personal_history"]
    }
    for i, b in enumerate(homes):
        baseline = population.forecast(b.query)
        methods = {
            ("population", 0): baseline,
            ("personal_constant", 15): np.full(len(b.query), statistic(b.train_y, task)),
            ("indoor5", 15): indoor5(b.train_x, b.train_y, b.query, binary=task == Task.START),
            ("tabpfn", 15): b.tabpfn,
        }
        for n, values in corrections.items():
            methods["adjusted", n] = np.clip(baseline + values[i], *limits)
            methods["other_adjustment", n] = np.clip(baseline + values[(i + 1) % len(homes)], *limits)
        for (name, n), p in methods.items():
            yield {
                "home": b.name,
                "task": task.value,
                "method": name,
                "n": n,
                "prediction": p.tolist(),
                "actual": b.actual.tolist(),
                **scores(task, b.actual, p),
            }


def summarize(records):
    groups = defaultdict(list)
    for rec in records:
        groups[rec["task"], rec["method"], rec["n"]].append(rec)
    rows = []
    for (task, method, n), samples in groups.items():
        base = groups[task, "population", 0]
        if [r["home"] for r in samples] != [r["home"] for r in base]:
            raise ValueError("unpaired population control")
        v = np.array([r["loss"] for r in samples])
        diff = v - np.array([r["loss"] for r in base])
        lo, hi = interval(diff) if method != "other_adjustment" else (None, None)
        rows.append(
            {
                "task": task,
                "method": method,
                "n": n,
                "homes": len(samples),
                "loss": float(v.mean()),
                "delta": float(diff.mean()),
                "lower": lo,
                "upper": hi,
                "win": float(np.mean(diff < -1e-6)),
            }
        )
    return rows


def study(cohort, verify=False):
    plan = read(PLAN)
    base = cohort.path
    name = plan["target_to_reference"][cohort.name]
    (other,) = [ref for ref in plan["target_to_reference"].values() if ref != name]
    banks = {"matched": name, "shifted": other}
    source = base / "studies" / "main"
    panel = read(source / "definition.json")["panel"]
    original = read(source / "summary.json")
    definition = {
        "plan": signature(plan),
        "reference": {k: read(RUNS / v / "examples.json")["content"] for k, v in banks.items()},
        "examples": read(base / "examples.json")["content"],
        "scores": original["id"],
        "code": source_signature(
            "reports/personalization.py",
            "replication/local.py",
            "studies/evaluate.py",
            "studies/summary.py",
        ),
    }
    uid = signature(definition)
    dest = base / "exploratory"
    predictions = dest / "population.parquet"
    summary = dest / "population.json"
    if verify:
        saved = read(summary)
        if saved["id"] != uid or saved["digest"] != digest(predictions):
            raise ValueError("population source mismatch")
    records, rows = [], []
    for task_name in plan["tasks"]:
        task = Task(task_name)
        homes = [target(cohort, key, task) for key in panel]
        for domain, donor in banks.items():
            population = reference(donor, cohort, task, plan, domain == "matched")
            output = list(compare(population, homes, plan))
            rows.extend({"domain": domain, "donor": donor, **item} for item in summarize(output))
            records.extend({"domain": domain, **item} for item in output)
    for r in rows:
        if r["method"] in ("tabpfn", "personal_constant"):
            model = (
                "tabpfn" if r["method"] == "tabpfn" else ("mean" if r["task"] == "start" else "median")
            )
            (expected,) = [
                v for v in original["metrics"] if v["task"] == r["task"] and v["model"] == model
            ]
            if not np.isclose(expected["loss"], r["loss"], rtol=0, atol=1e-10):
                raise ValueError("inconsistent reference loss")
    if verify:
        if (
            saved["metrics"] != rows
            or records != pq.read_table(predictions, use_threads=False).to_pylist()
        ):
            raise ValueError("population predictions changed")
    else:
        parquet(predictions, pa.Table.from_pylist(records))
        save(
            summary,
            {"id": uid, "definition": definition, "digest": digest(predictions), "metrics": rows},
        )
        table_csv(dest / "population.csv", rows)
    print(
        cohort.name,
        "population reference",
        banks,
        len(records),
        "records",
        "verified" if verify else "saved",
        flush=True,
    )
    return uid


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohorts", nargs="+", choices=read(PLAN)["target_to_reference"])
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    for label in args.cohorts:
        study(settings(label), args.verify)
