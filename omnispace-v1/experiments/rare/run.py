"""Development and evaluation paths. Keep the test reader outside the trainer."""

from __future__ import annotations

import gzip
import json
import time

import numpy as np

from omni import rare
from omni.series import ACTION

from .. import seal
from . import compare, domains, locked, metrics, models, stopping


def read_candidates(target):
    return json.loads(gzip.decompress((target / "models.json.gz").read_bytes()))


def portable_check(model, table, expected):
    picks = np.linspace(0, len(expected) - 1, num=min(len(expected), 96), dtype=int)
    durations = []
    values = []
    for i in picks:
        x = table["x"][i].tolist()
        action = ACTION[table["action"][i]]
        start = time.perf_counter_ns()
        p = rare.predict(model, x, action)
        durations.append((time.perf_counter_ns() - start) / 1e6)
        values.append(p)
    error = float(np.max(np.abs(np.asarray(values) - expected[picks])))
    if error > 1e-6:
        raise ValueError(f"离线移植偏差 {model['kind']}: {error}")
    return dict(
        portable_error=error,
        p50_ms=float(np.median(durations)),
        p95_ms=float(np.quantile(durations, 0.95)),
        samples=len(picks),
    )


def equality(original, other):
    error = float(np.max(np.abs(original - other)))
    if not error < 1e-6:
        raise ValueError(f"训练器与导出的模型不符 {error}")
    return error


def fit_all(design, target):
    tables = {k: domains.development(target, k) for k in domains.DEV}
    inputs = {k: models.Inputs.build(v["x"], v["action"]) for k, v in tables.items()}
    labels = {k: models.targets(v) for k, v in tables.items()}
    output = {}
    costs = {}
    for name in models.CANDIDATES:
        start = time.perf_counter()
        model, original = models.fit(name, inputs["fit"], labels["fit"], design.seed)
        p = original(inputs["cal"])
        models.rescale(model, p, labels["cal"][:, 0])
        values = models.forward(model, inputs["cal"])
        model["prices"] = stopping.continuation(values)
        seconds = time.perf_counter() - start
        audit = dict(
            seconds=seconds,
            bytes=len(gzip.compress(json.dumps(model).encode(), mtime=0)),
            max_native_error=max(
                equality(original(inputs[k]), models.forward(model, inputs[k], raw=True))
                for k in ("cal", "val_time", "val_unseen")
            ),
            calibration=model["scale"],
            prices=model["prices"],
        )
        audit.update(
            portable_check(model, tables["val_unseen"], models.forward(model, inputs["val_unseen"]))
        )
        output[name] = model
        costs[name] = audit
    with (target / "models.json.gz").open("xb") as f:
        f.write(gzip.compress(json.dumps(output, sort_keys=True, allow_nan=False).encode(), mtime=0))
    seal.write_json(target / "cost.json", costs)


def evaluate_group(table, candidates):
    inputs = models.Inputs.build(table["x"], table["action"])
    labels = models.targets(table)
    scores = {}
    panels = {}
    for key in models.CANDIDATES:
        model = candidates[key]
        raw = models.forward(model, inputs, raw=True)
        p = models.forward(model, inputs)
        scores[key], panels[key] = metrics.score(
            p, raw, labels, table["home"], table["day"], model["prices"]
        )
    if len(set(s["review"]["slots"] for s in scores.values())) != 1:
        raise ValueError("预算未对齐")
    return scores, panels


def assess(root, designs, selected=None):
    parts = domains.TEST if selected else ("val_time", "val_unseen")
    collected = {}
    for part in parts:
        reports = []
        panels = []
        for design in designs:
            target = domains.folder(root, design)
            candidates = read_candidates(target)
            table = domains.final(target, part) if selected else domains.development(target, part)
            report, panel = evaluate_group(table, candidates)
            reports.append(report)
            panels.append(panel)
            print(part, design.seed, report["mean"]["known"], flush=True)
        row = {"overall": compare.summarize(reports), "cohorts": reports}
        if selected:
            row["paired"] = compare.intervals(panels, selected)
        collected[part] = row
    if selected:
        collected["selected"] = selected
    else:
        collected["choice"] = compare.choice(
            collected["val_time"]["overall"], collected["val_unseen"]["overall"]
        )
    return collected


def dev(root, pilot):
    if (root / "selection.json").exists() or (root / "opened.json").exists():
        raise PermissionError("实验已锁定，禁止重新开发")
    domains.prepare(root, pilot)
    plans = domains.designs(pilot)
    for design in plans:
        target = domains.folder(root, design)
        if (target / "models.json.gz").exists():
            raise FileExistsError("训练产物已存在，请使用新目录")
        fit_all(design, target)
        print("trained", design.seed, flush=True)
    validation = assess(root, plans)
    seal.write_json(root / "validation.json", validation)
    locked.freeze_file(root / "development.json", locked.inputs(root, pilot))
    print("validation", validation["choice"]["selected"], flush=True)
