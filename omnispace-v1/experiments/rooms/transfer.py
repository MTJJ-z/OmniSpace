"""Reproduce the wattage failure with disjoint pilot seeds only."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from omni import room_channels as c

from . import fit, meter
from .families import PILOT, Design
from .inputs import resolve

COMPARE = ("linear", "trees", "entity_weight", "object_weight", "entity_gate", "object_gate")


def load(seed, d, part, profile):
    r, out, _ = meter.panel(seed, d, part, profile)
    feature = fit.Features.pack(resolve(r))
    return feature, out.labels()


def first_pass(small=False):
    fit.setup()
    d, seed = (Design.pilot(), PILOT[0]) if small else (Design(), PILOT[1])
    probes = {}
    truth = None
    overview = {}
    for k in meter.PROFILES:
        r, o, _ = meter.panel(seed, d, "valid_new", k)
        v = resolve(r)
        probes[k] = fit.Features.pack(v)
        if truth is None:
            truth = o.labels()
        else:
            np.testing.assert_array_equal(truth, o.labels())
        heat = r.values[:, c.TARGET, -1] == 1
        w = r.values[:, c.BATH.index("power"), -1]
        overview[k] = dict(
            off_max_w=float(w[~heat].max()),
            on_min_w=float(w[heat].min()),
            high_off=int(((w >= 1000) & ~heat).sum()),
            low_on=int(((w < 1000) & heat).sum()),
        )
    subset = (v.state[:, c.TARGET, -1] != c.OK) & (v.state[:, c.BATH.index("power"), -1] == c.OK)
    entries = {}
    for source in ("fixed", "mixed"):
        train = load(seed, d, "fit", source)
        cal = load(seed, d, "calibrate", source)
        entries[source] = {}
        for arm in fit.CANDIDATES if source == "fixed" else COMPARE:
            model, cost = fit.fit(arm, seed, d, *train, *cal)
            p = fit.Predictor(model)
            results = {}
            for k, inputs in probes.items():
                predicted = p(inputs)
                if k == "fixed":
                    hidden = predicted[:, 0]
                else:
                    # Changing the meter's hardware must not affect a fully
                    # masked task, even through a cached hidden representation.
                    np.testing.assert_array_equal(hidden, predicted[:, 0])
                error = (predicted - truth) ** 2
                scores = np.nanmean(error, axis=0)
                results[k] = dict(
                    mean=float(scores.mean()),
                    tasks=scores.tolist(),
                    missing_heat_10=float(np.nanmean(error[subset, 1])),
                )
            entries[source][arm] = dict(results=results, cost=cost)
            print(source, arm, [round(row["mean"], 6) for row in results.values()], flush=True)
    return dict(
        pilot=seed,
        homes=d.review,
        episodes=len(truth),
        wattage=overview,
        missing_heat_10=int(np.isfinite(truth[subset, 1]).sum()),
        trials=entries,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--small", action="store_true")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("需要新的输出路径")
    data = first_pass(args.small)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as out:
        json.dump(data, out, allow_nan=False, indent=2)


if __name__ == "__main__":
    main()
