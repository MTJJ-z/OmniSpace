"""Deterministic fitting, validation-only timing and checkpoints for each candidate."""

from __future__ import annotations

import gzip
from pathlib import Path
from time import perf_counter, perf_counter_ns

import numpy as np

from omni import room_graph as g

from ..asking.ledger import fingerprint, json_bytes
from . import design, fit, metrics, panels
from . import families as f
from .ledger import prediction, receipt, save_prediction, stamp, verify_receipt
from .net import tables


def shape(arm, pack, cut=None):
    name = design.ARMS[arm][0]
    if name not in g.NEURAL or name == "dense":
        return {}
    unit = name.split("_")[0]
    graph = tables(unit, "all" if name == "object_local" else cut)
    size = np.asarray(graph.size)[pack.layout]
    edges = np.asarray(graph.edges)[pack.layout]
    return dict(
        nodes=float(size.mean()),
        min_nodes=int(size.min()),
        max_nodes=int(size.max()),
        edges=float(edges.mean()),
        padded_nodes=max(graph.size),
    )


def timing(predictor, pack, cuts, pilot):
    """End-to-end inference from an already encoded sample, including calibration.
    Interleave full and compact variants to avoid timing them in fixed order.
    """
    n = 24 if pilot else 120
    rng = np.random.default_rng(5711)
    results = {k: [] for k in cuts}
    for i, j in enumerate(rng.integers(0, len(pack), n + 8)):
        one = pack.take(slice(j, j + 1))
        for k in rng.permutation(len(cuts)):
            tag = cuts[k]
            start = perf_counter_ns()
            predictor(one, None if tag == "base" else tag)
            elapsed = (perf_counter_ns() - start) / 1000.0
            if i >= 8:
                results[tag].append(elapsed)
    return {
        k: dict(samples=n, median_us=float(np.median(times)), p95_us=float(np.quantile(times, 0.95)))
        for k, times in results.items()
    }


def path_for(study, seed, arm):
    if seed not in study.seeds or arm not in design.ARMS:
        raise ValueError("候选不存在")
    return study.root / "development" / str(seed) / f"{arm}.json.gz"


def load(study, seed, arm):
    path = path_for(study, seed, arm)
    doc = verify_receipt(path)
    name, scenario = design.ARMS[arm]
    if not (
        doc["sealed"] == study.id
        and doc["arm"] == arm
        and doc["scenario"] == scenario
        and doc["model"]["name"] == name
        and doc["model"]["seed"] == seed
    ):
        raise ValueError("模型与分区不匹配")
    return doc


def train(study, seed):
    study.guard_dev()
    cal = study.view(seed, "calibrate")
    targets = study.labels(seed, "calibrate").y
    train = {case: study.view(seed, "fit", case) for case in ("main", "varied")}
    y = study.labels(seed, "fit").y
    probe = study.view(seed, "valid_new")
    for arm, (name, source) in design.ARMS.items():
        path = path_for(study, seed, arm)
        if path.exists():
            load(study, seed, arm)
            continue
        study.guard_dev()
        model, cost = fit.fit(name, seed, study.d, train[source], y, cal, targets)
        evaluator = fit.Predictor(model)
        cost.update(shape(arm, probe))
        cost["bytes"] = len(gzip.compress(json_bytes(model), compresslevel=6, mtime=0))
        cost["latency"] = timing(evaluator, probe, ("base",), study.pilot)["base"]
        doc = dict(sealed=study.id, arm=arm, scenario=source, model=model, cost=cost)
        study.guard_dev()
        receipt(path, doc)
        print("fit", seed, arm, round(cost["total_s"], 2), "s", flush=True)


def forecast_file(path: Path, group, key, cases, samples, compute):
    if not path.exists():
        batches = {}
        for label in cases:
            batches[label] = compute(label)
        save_prediction(path, group, key, batches)
    return prediction(path, group, key, cases, samples)


def cost_key(study, seed, arm):
    return fingerprint(path_for(study, seed, arm))


def sample_count(study, part):
    return len(study.d.cohort(part)) * len(study.d.days(part))


def predict_cases(study, seed, part, arm, cases, observations, folder, authority):
    path = folder / f"{arm}.npz"
    key = f"{seed}/{part}/{arm}"
    group = stamp(dict(authority=authority, model=cost_key(study, seed, arm)))
    forward = fit.Predictor(load(study, seed, arm)["model"])
    raw = forecast_file(
        path, group, key, cases, sample_count(study, part), lambda k: forward(observations[k])
    )
    # Every meter intervention must leave the typical head exactly unchanged.
    for k in ("shifted", "cycling", "no_meter"):
        if k in raw and not np.array_equal(raw["main"][:, 0], raw[k][:, 0]):
            raise AssertionError(("功率泄漏", arm, k))
    return raw


def cuts(study, seed, part, arm, full, folder, authority):
    path = folder / "cuts.npz"
    key = f"{seed}/{part}/{arm}/cuts"
    group = stamp(dict(authority=authority, model=cost_key(study, seed, arm)))
    forward = fit.Predictor(load(study, seed, arm)["model"])
    return forecast_file(
        path,
        group,
        key,
        design.ablations(),
        sample_count(study, part),
        lambda name: forward(full, None if name == "base" else name),
    )


def validate(study, seed):
    study.guard_dev()
    base = study.root / "development" / str(seed)
    path = base / "validation.json.gz"
    if path.exists():
        saved = verify_receipt(path)
        if saved["sealed"] != study.id or saved["seed"] != seed:
            raise ValueError("验证报告与分区不一致")
        return saved
    stats = {}
    for part in f.VALID:
        folder = base / part
        bank = {case: study.view(seed, part, case) for case in panels.MAIN}
        book = study.labels(seed, part)
        scores = {}
        for arm in design.ARMS:
            out = predict_cases(
                study, seed, part, arm, design.validation_cases(arm), bank, folder, study.id
            )
            scores[arm] = {tag: metrics.describe(book, p) for tag, p in out.items()}
        stats[part] = scores
    data = dict(sealed=study.id, seed=seed, results=stats)
    study.guard_dev()
    receipt(path, data)
    print("validated", seed, flush=True)
    return data


def screen(study, seed, arm):
    study.guard_dev()
    path = study.root / "development" / str(seed) / "screen.json.gz"
    if path.exists():
        data = verify_receipt(path)
        if data["arm"] != arm or data["sealed"] != study.id or data["seed"] != seed:
            raise ValueError("遮挡模型不匹配")
        return data
    stats = {}
    for part in f.VALID:
        book = study.labels(seed, part)
        main = study.view(seed, part)
        folder = path.parent / part
        start = perf_counter()
        assessed = cuts(study, seed, part, arm, main, folder, study.id)
        reference = predict_cases(
            study, seed, part, arm, design.validation_cases(arm), {}, folder, study.id
        )
        np.testing.assert_array_equal(assessed["base"], reference["main"])
        stats[part] = {tag: metrics.describe(book, p, details=True) for tag, p in assessed.items()}
        print("masks", seed, part, len(assessed), round(perf_counter() - start, 2), "s", flush=True)
    sample = study.view(seed, "valid_new")
    shapes = {k: shape(arm, sample, None if k == "base" else k) for k in design.ablations()}
    latency = timing(
        fit.Predictor(load(study, seed, arm)["model"]), sample, ("base", *g.COMPACT), study.pilot
    )
    result = dict(sealed=study.id, arm=arm, seed=seed, results=stats, graph=shapes, latency=latency)
    study.guard_dev()
    receipt(path, result)
    return result


def evidence(study, seed, book, part, arm, *, ablate=False):
    """Read an existing validation batch without creating or repairing anything."""
    file = "cuts" if ablate else arm
    path = study.root / "development" / str(seed) / part / f"{file}.npz"
    key = f"{seed}/{part}/{arm}" + ("/cuts" if ablate else "")
    group = stamp(dict(authority=study.id, model=cost_key(study, seed, arm)))
    names = design.ablations() if ablate else design.validation_cases(arm)
    batches = prediction(path, group, key, names, sample_count(study, part))
    scores = {tag: metrics.describe(book, p, details=ablate) for tag, p in batches.items()}
    return batches, scores


def cross_check(study, seed, validation, screening):
    """Recompute the receipts that determine both model and compact selection.
    Merely fingerprinting a directory at lock time can bless a replaced file.
    """
    chosen = screening["arm"]
    for part in f.VALID:
        labels = study.labels(seed, part)
        measured, stats = evidence(study, seed, labels, part, chosen, ablate=True)
        if stats != screening["results"][part]:
            raise ValueError("遮挡报告与保存的预测不一致")
        recomputed = {}
        for name in design.ARMS:
            batches, recomputed[name] = evidence(study, seed, labels, part, name)
            if name == chosen:
                np.testing.assert_array_equal(batches["main"], measured["base"])
        if recomputed != validation["results"][part]:
            raise ValueError("验证成绩与保存的预测不一致")
    pack = study.view(seed, "valid_new")
    for tag in design.ablations():
        expected = shape(chosen, pack, None if tag == "base" else tag)
        if expected != screening["graph"][tag]:
            raise ValueError("图规模与候选不一致")
