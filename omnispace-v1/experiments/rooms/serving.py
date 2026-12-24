"""Measure single-example latency on validation observations only.

Compare equivalent five-task outputs on the same pinned models. Report the
separate cost of a browser's typical-only and future-only request. Do not
select any model or prune the graph here.
"""

from __future__ import annotations

import argparse
import platform
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import numpy as np

from omni import room_channels as c
from omni import room_runtime as rt

from ..asking.ledger import arrays, fingerprint, read, write
from . import bench, design, fit, inputs, ledger, selection, showcase

WARMUP = 8
SEED = 31651


def jobs(decision):
    pairs = {arm: (arm, None) for arm in design.ARMS}
    if name := decision["shadow"]["disabled"]:
        pairs["shadow"] = (decision["graph"], name)
    return pairs


def bench_seed(study, decision, seed, n):
    key = f"{seed}/valid_new/main.npz"
    observations = inputs.View(**arrays(study.root / "data" / key, study.data[key]))
    pack = fit.Features.pack(observations)
    rng = np.random.default_rng([SEED, seed])
    picks = rng.choice(len(pack), n + WARMUP, replace=False)
    arms = jobs(decision)
    models = {k: bench.load(study, seed, arm)["model"] for k, (arm, _) in arms.items()}
    forward = {k: fit.Predictor(m) for k, m in models.items()}
    seen = {k: [] for k in arms}
    encode = []
    worst = {k: 0.0 for k in arms}
    for i, j in enumerate(picks):
        raw = showcase.export_view(observations, j)
        one = pack.take(slice(j, j + 1))
        start = perf_counter_ns()
        before = rt.Context.encode(**raw, typical=True)
        middle = perf_counter_ns()
        after = rt.Context.encode(**raw, typical=False)
        end = perf_counter_ns()
        if i >= WARMUP:
            encode.append([middle - start, end - middle])
        np.testing.assert_array_equal(before.x, inputs.mask(one.x, True)[0])
        np.testing.assert_array_equal(after.x, one.x[0])
        for label in rng.permutation(tuple(arms)).tolist():
            model, reference = models[label], forward[label]
            cut = arms[label][1]
            order = rng.permutation(3)
            times = [0, 0, 0]
            for job in order:
                start = perf_counter_ns()
                if job == 0:
                    expected = reference(one, cut)
                elif job == 1:
                    typical = rt.infer(model, before, cut)[0]
                else:
                    future = rt.infer(model, after, cut)[0]
                times[job] = perf_counter_ns() - start
            values = typical | future
            worst[label] = max(worst[label], showcase.error([values[k] for k in c.TASKS], expected[0]))
            if i >= WARMUP:
                seen[label].append(times + [times[1] + times[2]])
    return dict(seed=seed, encoding=encode, timing=seen, errors=worst)


def stats(rows):
    values = np.array(rows, dtype=float) / 1e3
    return dict(
        median_us=float(np.median(np.median(values, axis=1))),
        p95_us=float(np.median(np.quantile(values, 0.95, axis=1))),
        per_seed_median=np.median(values, axis=1).tolist(),
    )


def summarize(raw, decision):
    arms = {}
    for name in jobs(decision):
        samples = np.asarray([v["timing"][name] for v in raw])
        arms[name] = {
            key: stats(samples[:, :, j])
            for j, key in enumerate(("framework", "typical", "future", "both"))
        }
        arms[name]["max_abs"] = max(v["errors"][name] for v in raw)
    shadow = None
    if "shadow" in arms:
        shadow = {}
        for variant in ("framework", "typical", "future", "both"):
            slim = arms["shadow"][variant]["per_seed_median"]
            base = arms[decision["graph"]][variant]["per_seed_median"]
            gains = [1 - b / a for a, b in zip(base, slim, strict=True)]
            shadow[variant] = dict(median_gain=median(gains), per_seed=gains)
    enc = np.asarray([v["encoding"] for v in raw])
    return dict(
        arms=arms,
        shadow=shadow,
        encoding=dict(typical=stats(enc[:, :, 0]), future=stats(enc[:, :, 1])),
        samples_per_seed=len(raw[0]["encoding"]),
        checked=sum(len(a["encoding"]) + WARMUP for a in raw) * len(arms) * len(c.TASKS),
    )


def run(root, pilot=False):
    fit.setup()
    study = ledger.Study(root, pilot)
    decision = selection.locked(study)
    link = fingerprint(root / "selection.json")
    raw = []
    for seed in study.seeds:
        raw.append(bench_seed(study, decision, seed, 16 if pilot else 96))
        print("checked", seed, "max", max(raw[-1]["errors"].values()), flush=True)
    if decision != selection.locked(study) or link != fingerprint(root / "selection.json"):
        raise ValueError("锁定结果已变化")
    details = summarize(raw, decision)
    return details | dict(
        pilot=pilot,
        synthetic=True,
        sample_source="valid_new",
        selection=link,
        order_seed=SEED,
        warmup=WARMUP,
        host=platform.machine(),
        python=platform.python_version(),
        raw_ns=raw,
        graph=decision["graph"],
        shadow_cut=decision["shadow"]["disabled"],
    )


def snapshot(study, path):
    data = read(path)
    decision = selection.locked(study)
    n = 16 if study.pilot else 96
    raw = data.pop("raw_ns")
    if (
        data["selection"] != fingerprint(study.root / "selection.json")
        or data["pilot"] != study.pilot
        or data["graph"] != decision["graph"]
        or data["shadow_cut"] != decision["shadow"]["disabled"]
        or data["sample_source"] != "valid_new"
        or [doc["seed"] for doc in raw] != list(study.seeds)
    ):
        raise ValueError("计时和已锁定模型不匹配")
    for doc in raw:
        if set(doc["timing"]) != set(jobs(decision)) or set(doc["timing"]) != set(doc["errors"]):
            raise ValueError("计时比较缺少模型")
        for times in doc["timing"].values():
            t = np.array(times)
            if (
                t.shape != (n, 4)
                or t.dtype.kind != "i"
                or (t < 0).any()
                or not np.array_equal(t[:, 3], t[:, 1] + t[:, 2])
            ):
                raise ValueError("计时样本不完整")
        if max(doc["errors"].values()) > showcase.LIMIT:
            raise ValueError("计时样本推断不一致")
    summary = summarize(raw, decision)
    if any(data[k] != v for k, v in summary.items()):
        raise ValueError("计时汇总与样本不符")
    return data | dict(source_sha256=fingerprint(path))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pilot", action="store_true")
    args = p.parse_args()
    base = args.root.resolve()
    if args.out.resolve().is_relative_to(base):
        raise ValueError("请写入试验目录之外")
    data = run(base, args.pilot)
    checksum = write(args.out, data)
    print("checked", data["checked"], "probabilities", checksum)


if __name__ == "__main__":
    main()
