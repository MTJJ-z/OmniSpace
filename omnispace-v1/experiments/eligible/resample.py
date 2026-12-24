"""Post-hoc sensitivity to the logged random assignments, conditional on the simulator.

This diagnostic requires the sealed potential outcomes. It is not available on
ordinary event logs. No model is trained or selected using these replicates.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.stats import t

from omni.d2_policy import BENCHMARK

from ..asking.ledger import fingerprint, write
from ..d2.effect import paired
from ..d2.population import minutes
from ..d2.score import concatenate
from .population import GROUPS
from .run import Study
from .score import PRIMARY, population

BATCH = 32
ROOT_SEED = 81283
DEFAULT = 4096


@dataclass(frozen=True)
class Fixed:
    delta: np.ndarray
    probability: np.ndarray
    slope: np.ndarray
    raw_slope: np.ndarray
    logged: np.ndarray
    same: np.ndarray
    batches: int

    def spread(self, slope):
        # Assignments are independent *across different events* in this generator.
        p = self.probability
        return float(np.sqrt(np.sum((p * (1 - p)) * slope**2)) / len(self.delta))

    def evaluate(self, actions):
        if actions.shape[-2:] != self.probability.shape or actions.dtype.kind != "b":
            raise ValueError("抽样与已选两条路径不匹配")
        return self.delta + ((self.probability - actions) * self.slope).sum(axis=-1)


def fixed(parts):
    panel, plan, log, batch = population(parts, "eligible")
    # Verify that the fast, balanced cluster calculation below applies.
    unique, counts = np.unique(batch, return_counts=True)
    n = len(panel.home)
    if (
        len(unique) < 2
        or np.ptp(counts)
        or n % 2
        or not np.array_equal(batch, np.repeat(unique, counts))
        or not np.array_equal(panel.home[::2], panel.home[1::2])
        or len(np.unique(panel.home)) != n // 2
        or np.any(batch[::2] != batch[1::2])
    ):
        raise ValueError("需要连续的成对成员与等大批次")
    hidden = concatenate([part[-1] for part in parts])
    picks = np.column_stack([plan.pick(PRIMARY), plan.pick(BENCHMARK)])
    if np.any(picks < 0):
        raise ValueError("必须每人各有一次尝试")
    ix = (np.arange(n)[:, None], picks)
    p = log.propensity[ix]
    if not np.all((p >= 0.05) & (p <= 0.95)):
        raise ValueError("历史分配没有重叠")
    y0, y1 = minutes(hidden.quiet[ix]), minutes(hidden.remind[ix])
    q0, q1 = plan.q0[ix], plan.q1[ix]
    # If the selections coincide the *same* action, response and residual
    # cancel exactly, even across simulated reassignments.
    same = picks[:, 0] == picks[:, 1]
    weight = (~same)[:, None] * np.array([1.0, -1.0])
    truth = ((y0 - y1) * weight).sum(axis=1)
    # AIPW minus the known potential-outcome contrast is exactly
    # (p-A) times [(Yquiet-qquiet)/(1-p) + (Yremind-qremind)/p].
    slope = weight * ((y0 - q0) / (1 - p) + (y1 - q1) / p)
    raw_slope = weight * (y0 / (1 - p) + y1 / p)
    return Fixed(truth, p, slope, raw_slope, log.assigned[ix], same, len(unique))


def intervals(rows, batches):
    """Broadcast the same paired calculation over each resampled experiment."""
    homes = rows.reshape(len(rows), batches, -1, 2).mean(axis=3)
    size = homes.shape[1] * homes.shape[2]
    center = homes.mean(axis=2)
    values = center.mean(axis=1)
    residual = homes - center[:, :, None]
    half = 1.96 * np.sqrt((residual**2).sum(axis=(1, 2)) / ((size - batches) * size))
    seed = t.ppf(0.975, batches - 1) * center.std(axis=1, ddof=1) / np.sqrt(batches)
    return values, half, seed


def actual_check(parts, data, observed, simulation):
    view, _, _, batch = population(parts, "eligible")
    x = paired(data.evaluate(data.logged), view.home, batch)
    truth = paired(data.delta, view.home, batch)
    for calculated, original in ((x, observed), (truth, simulation)):
        for key in ("mean", "household_95", "seed_t_95", "per_seed"):
            if not np.allclose(calculated[key], original[key], atol=1e-11, rtol=0):
                raise ValueError("重新推导与既有估计不符")
    return x, truth


def fraction(mask):
    rate = float(mask.mean())
    return dict(
        count=int(mask.sum()), fraction=rate, mc_se=float(np.sqrt(rate * (1 - rate) / len(mask)))
    )


def repeat(parts, observed, simulation, draws, seed):
    data = fixed(parts)
    x, truth = actual_check(parts, data, observed, simulation)
    if type(draws) is not int or draws < 2:
        raise ValueError("至少需要两次重抽")
    rng = np.random.default_rng(seed)
    triplets = []
    p = data.probability
    for start in range(0, draws, BATCH):
        actions = rng.random((min(BATCH, draws - start), *p.shape)) < p
        # Both columns are one draw for a shared selection. Its coefficient is zero.
        actions[:, data.same, 1] = actions[:, data.same, 0]
        triplets.append(intervals(data.evaluate(actions), data.batches))
    values, h, s = (np.concatenate(blocks) for blocks in zip(*triplets, strict=True))
    target = truth["mean"]
    diff = values - target
    h_positive = values > h
    s_positive = values > s
    tail = int((abs(diff) >= abs(x["mean"] - target)).sum())
    edges = np.arange(-3, 3.01, 0.1)
    freq = np.histogram(np.clip(diff, edges[0], edges[-1]), bins=edges)[0]
    return dict(
        conditional_simulation=True,
        logged=x,
        truth=truth,
        assignment_seed=seed,
        draws=draws,
        members=len(data.delta),
        assignment_sd=data.spread(data.slope),
        unadjusted_ips_sd=data.spread(data.raw_slope),
        empirical_sd=float(values.std(ddof=1)),
        empirical_mean=float(values.mean()),
        error_percentiles=np.percentile(diff, [2.5, 50, 97.5]).tolist(),
        absolute_tail=dict(count=tail, smoothed=(tail + 1) / (draws + 1)),
        household_covers_truth=fraction(abs(diff) <= h),
        seed_covers_truth=fraction(abs(diff) <= s),
        household_positive=fraction(h_positive),
        seed_positive=fraction(s_positive),
        both_positive=fraction(h_positive & s_positive),
        histogram=dict(
            start=-3,
            step=0.1,
            counts=freq.tolist(),
            low=int((diff < edges[0]).sum()),
            high=int((diff > edges[-1]).sum()),
        ),
    )


def run(root, dest, draws=DEFAULT, pilot=False):
    study = Study(root, pilot)
    source = study.verify()
    if study.root.resolve() in dest.resolve().parents:
        raise ValueError("诊断输出须放在已封存试验目录之外")
    observed = study.checked("observed.json")
    simulated = study.checked("simulation.json")
    # The audit guard already verified *all* receipts, including the oracle report.
    study.open("reveal")
    results = {}
    for i, group in enumerate(GROUPS):
        settings = [
            table[group]["eligible"]["arms"][PRIMARY]["vs_agent"] for table in (observed, simulated)
        ]
        results[group] = repeat(
            study.parts(group), settings[0]["effect"], settings[1], draws, ROOT_SEED + i
        )
        print(group, results[group]["both_positive"]["count"], draws, flush=True)
    if study.verify() != source:
        raise ValueError("分析期间主试验有变动")
    output = dict(
        source=source,
        code=fingerprint(Path(__file__)),
        posthoc=True,
        pilot=pilot,
        policy=PRIMARY,
        comparison=BENCHMARK,
        mode="eligible",
        groups=results,
    )
    return write(dest, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--draws", type=int, default=DEFAULT)
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    print(run(args.root, args.out, args.draws, args.pilot))


if __name__ == "__main__":
    main()
