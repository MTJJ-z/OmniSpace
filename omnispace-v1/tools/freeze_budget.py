"""Assemble checked synthetic summaries for the offline UI, without household logs."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from experiments.asking.ledger import fingerprint, read, write
from experiments.eligible import resample
from experiments.eligible.population import GROUPS, Cohort
from experiments.eligible.run import Study
from experiments.eligible.score import MODES, PRIMARY
from omni import budget_archive as demo
from omni.d2 import REASONS, SLOTS
from omni.d2_policy import ARMS, BENCHMARK


def samples(parts, diag):
    """Recreate anonymous aggregate draws and reconcile with the separate audit."""
    data = resample.fixed(parts)
    rng = np.random.default_rng(diag["assignment_seed"])
    chunks = []
    draws = diag["draws"]
    for i in range(0, draws, resample.BATCH):
        size = min(draws - i, resample.BATCH)
        a = rng.random((size, *data.probability.shape)) < data.probability
        a[:, data.same, 1] = a[:, data.same, 0]
        chunks.append(np.column_stack(resample.intervals(data.evaluate(a), data.batches)))
    rows = np.concatenate(chunks)
    if rows.shape != (resample.DEFAULT, 3) or not np.all(np.isfinite(rows)):
        raise ValueError("重抽结果长度无效")
    values, home, seeds = rows.T
    for key, mask in (
        ("household_positive", values > home),
        ("seed_positive", values > seeds),
        ("both_positive", (values > home) & (values > seeds)),
    ):
        if mask.sum() != diag[key]["count"]:
            raise ValueError("两种区间未对齐")
    if not np.isclose(values.mean(), diag["empirical_mean"], atol=1e-12, rtol=0) or not np.isclose(
        values.std(ddof=1), diag["empirical_sd"], atol=1e-12, rtol=0
    ):
        raise ValueError("估计分布改变")
    error = values - diag["truth"]["mean"]
    bins = np.arange(-3, 3.01, 0.1)
    histogram = np.histogram(np.clip(error, bins[0], bins[-1]), bins=bins)[0]
    if histogram.tolist() != diag["histogram"]["counts"]:
        raise ValueError("分布与标准诊断不一致")
    return rows.tolist()


def cards(parts, group):
    items = []
    verified = 0
    if demo.EXAMPLES % len(parts):
        raise ValueError("采样数无法按批次均分")
    for seed, stream, plans, _, _ in parts:
        cohort = Cohort(seed, group)
        calendar = plans.attempt(stream, "calendar")
        eligible = plans.attempt(stream, "eligible")
        for person in range(demo.EXAMPLES // len(parts)):
            steps = []
            k = 0
            for gate in stream.reason[person]:
                if gate < 0:
                    break
                step = {"gate": REASONS[gate]}
                if not gate:
                    step["values"] = stream.x[person, k].tolist()
                    k += 1
                steps.append(step)
            if k != SLOTS:
                raise ValueError("个人复查次数不完整")
            card = dict(model=cohort.model, uniform=int(stream.uniform[person]), steps=steps)
            items.append(card)
            for col, arm in enumerate(ARMS):
                a, b = int(calendar[person, col]), int(eligible[person, col])
                actual = demo.play(card, arm, len(steps))
                target = dict(
                    calendar=a + 1 if a >= 0 else None,
                    eligible=b + 1,
                    by_four=b + 1 if b < SLOTS else None,
                )
                if not actual["finished"] or actual["degraded"] or actual["attempts"] != target:
                    raise ValueError(f"网页选择与封存方案不一致 {group}/{arm}/{person}")
                verified += len(MODES)
    print(group, "member streams", len(items), "strategy paths", verified, flush=True)
    return items


def report(group, observed, oracle):
    row = {k: observed[k] for k in ("people", "homes", "passed", "gates", "reviews", "days_to_four")}
    views = {}
    for mode in MODES:
        o = observed[mode]
        t = oracle[mode]
        arms = {}
        for k in ARMS:
            actual = o["arms"][k]
            latent = t["arms"][k]
            arms[k] = dict(
                planned=actual["planned"],
                elapsed=actual["elapsed"],
                assigned=actual["assigned"],
                delivered=actual["reached"],
                ratings=actual["ratings"][-1],
                estimate=actual["estimates"]["effect"],
                vs_agent=actual["vs_agent"],
                simulation=latent,
            )
        views[mode] = dict(
            arms=arms,
            contrast=o["contrast"],
            potential=t["potential"],
            opportunities=t["opportunities"],
        )
    return dict(group=group, views=views, policy=PRIMARY, peer=BENCHMARK, synthetic=True, **row)


def freeze(root, diagnostic, out):
    study = Study(root)
    source = study.verify()
    result = read(diagnostic)
    if (
        result["source"] != source
        or result["pilot"]
        or not result["posthoc"]
        or result["code"] != fingerprint(Path(resample.__file__))
        or result["policy"] != PRIMARY
        or result["comparison"] != BENCHMARK
        or result["mode"] != "eligible"
    ):
        raise ValueError("诊断文件与正式试验不匹配")
    seen = study.checked("observed.json")
    hidden = study.checked("simulation.json")
    study.open("reveal")
    digests = {}
    for i, group in enumerate(GROUPS):
        parts = study.parts(group)
        info = result["groups"][group]
        if info["assignment_seed"] != resample.ROOT_SEED + i:
            raise ValueError("重抽种子有变化")
        # The algebraic expansion may round differently from the original expression.
        for actual, expected in (
            (info["logged"], seen[group]["eligible"]["arms"][PRIMARY]["vs_agent"]["effect"]),
            (info["truth"], hidden[group]["eligible"]["arms"][PRIMARY]["vs_agent"]),
        ):
            if any(not np.allclose(actual[k], expected[k], atol=1e-11, rtol=0) for k in expected):
                raise ValueError("诊断与封存报告未对齐")
        public = report(group, seen[group], hidden[group])
        suffixed = {
            "report": public,
            "repeat": dict(group=group, trace=samples(parts, info), info=info, synthetic=True),
            "cases": cards(parts, group),
        }
        for suffix, body in suffixed.items():
            name = f"{group}-{suffix}"
            digests[name] = write(out / f"{name}.json.gz", body)
    if study.verify() != source:
        raise ValueError("封存内容变动")
    return write(
        out / "index.json",
        dict(
            files=digests,
            source=source,
            diagnostic=fingerprint(diagnostic),
            examples=demo.EXAMPLES,
            draws=resample.DEFAULT,
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--diagnostic", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print("Index", freeze(args.root, args.diagnostic, args.out))


if __name__ == "__main__":
    main()
