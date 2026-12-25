"""Score temperature-only comparisons and history strata from independent forecast files."""

import argparse
from collections import defaultdict

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from homelearn.contracts import Task
from homelearn.replication.local import indoor5, mode_median, routed
from homelearn.runtime import read, save
from homelearn.storage import parquet, settings
from homelearn.studies.evaluate import scores
from homelearn.studies.summary import interval, table_csv


def evaluate(history, rows):
    inputs = {r["model"]: r for r in rows}
    ref = inputs["tabpfn"]
    past, future = ref["train_days"], ref["test_days"]
    task = Task(ref["task"])
    if len(past) != 15 or len(future) != 14 or max(past) >= min(future):
        raise ValueError("requires a 15 to 14 chronological block")
    if any(
        r["train_days"] != past or r["test_days"] != future or r["actual"] != ref["actual"] for r in rows
    ):
        raise ValueError("unaligned outcomes")
    truth = history[task.value][future]
    if not np.array_equal(truth, ref["actual"]):
        raise ValueError("forecast targets do not match observations")
    base = "mean" if task == Task.START else "median"
    predictions = {k: np.asarray(inputs[k]["prediction"]) for k in (base, "forest", "tabpfn")}
    x = history["indoor"][past]
    y = history[task.value][past]
    query = history["indoor"][future]
    predictions["indoor5"] = indoor5(x, y, query, binary=task == Task.START)
    group, diagnostic = "", ""
    if task == Task.TEMP:
        m = history["mode"][past]
        predictions["mode_median"] = mode_median(x, y, m, query)
        predictions["routed"] = routed(m, y, predictions["tabpfn"])
        group = "one_mode" if len(set(m)) == 1 else "both_modes"
        if group == "one_mode":
            # The split below explains errors only. It must never select a predictor.
            diagnostic = "new_mode" if set(history["mode"][future]) - set(m) else "same_mode"
    for model, pred in predictions.items():
        metric = scores(task, truth, pred)
        if model in inputs and not np.isclose(inputs[model]["loss"], metric["loss"]):
            raise ArithmeticError("source loss mismatch")
        if task == Task.TEMP:
            err = np.abs(np.floor(pred + 0.5) - truth)
            metric.update({"rounded_mae": float(err.mean()), "hit": float(np.mean(err <= 1))})
        else:
            metric.update({"rounded_mae": None, "hit": metric["accuracy"]})
        yield {
            "home": ref["home"],
            "task": task.value,
            "model": model,
            "group": group,
            "diagnosis": diagnostic,
            **metric,
            "prediction": pred.tolist(),
        }


def summarize(records):
    groups = defaultdict(lambda: defaultdict(dict))
    for r in records:
        for split in ["all", r["group"], r["diagnosis"]]:
            if split:
                arm = groups[r["task"], split][r["model"]]
                if r["home"] in arm:
                    raise ValueError("duplicate household")
                arm[r["home"]] = r
    table = []
    for (task, split), models in sorted(groups.items()):
        for method, values in sorted(models.items()):
            household = list(values)
            losses = np.array([values[k]["loss"] for k in household])
            for baseline in ("mean" if task == "start" else "median", "tabpfn"):
                other = models[baseline]
                if values.keys() != other.keys():
                    raise ValueError("unpaired homes")
                delta = losses - np.array([other[k]["loss"] for k in household])
                lo, hi = interval(delta)
                table.append(
                    {
                        "task": task,
                        "group": split,
                        "homes": len(household),
                        "model": method,
                        "loss": float(losses.mean()),
                        "median_loss": float(np.median(losses)),
                        "p90_loss": float(np.quantile(losses, 0.90)),
                        "hit": float(np.mean([values[k]["hit"] for k in household])),
                        "control": baseline,
                        "delta": float(delta.mean()),
                        "lower": lo,
                        "upper": hi,
                        "median_delta": float(np.median(delta)),
                        "win": float(np.mean(delta < -1e-6)),
                        "tie": float(np.mean(np.abs(delta) <= 1e-6)),
                    }
                )
    return table


def report(cohort, arm="main"):
    base = cohort.path / "studies" / arm
    output = cohort.path / "exploratory"
    definition = read(base / "definition.json")
    records = []
    for key in definition["panel"]:
        path = base / "forecasts" / (key + ".parquet")
        rows = pq.read_table(path, use_threads=False).to_pylist()
        history = pq.read_table(
            cohort.path / "examples" / (key + ".parquet"),
            columns=["indoor", "start", "setpoint", "mode"],
            use_threads=False,
        )
        columns = {name: history[name].to_numpy().astype(float) for name in history.column_names}
        for task in ("setpoint", "start"):
            current = [r for r in rows if r["task"] == task]
            if current:
                records.extend(evaluate(columns, current))
    metrics = summarize(records)
    source = read(base / "summary.json")["metrics"]
    for r in metrics:
        if r["group"] == "all" and r["model"] in ("tabpfn", "median", "mean", "forest"):
            ref = next(m for m in source if m["task"] == r["task"] and m["model"] == r["model"])
            if ref["homes"] != r["homes"] or not np.isclose(ref["loss"], r["loss"]):
                raise ArithmeticError("reference summary mismatch")
    output.mkdir(parents=True, exist_ok=True)
    parquet(output / "personal.parquet", pa.Table.from_pylist(records))
    table_csv(output / "personal.csv", metrics)
    save(
        output / "personal.json",
        {"source": read(base / "finished.json")["id"], "comparison": arm, "metrics": metrics},
    )
    print(cohort.name, len(metrics), "temperature comparisons", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohorts", nargs="+")
    args = parser.parse_args()
    for cohort in args.cohorts:
        report(settings(cohort))
