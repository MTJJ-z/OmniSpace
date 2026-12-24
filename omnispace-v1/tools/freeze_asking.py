"""Export aggregate evidence and an independent set of illustrative trajectories."""

from __future__ import annotations

import argparse
import statistics
from pathlib import Path

from experiments.asking import branches, ledger, policy, population, run
from omni.ask_archive import simulate
from omni.ask_runtime import ARMS, FOLLOW, REPLIES, SLOTS, WEEK_END

# Chosen to illustrate boundaries (including both signs of the timing effect).
# This separate cohort is never used for model selection or performance reporting.
DIAGNOSTIC_SEED = 9119
SAMPLES = (9, 20, 21, 7, 580, 24, 43, 15, 190, 2)


def compare(model, cases, panel, answers):
    reference = policy.replay(panel, model)
    observed = branches.derive(panel, answers)
    for arm in ARMS:
        for idx, i in enumerate(SAMPLES):

            def frame(t, idx=idx, arm=arm):
                return simulate(model, cases[idx], idx + 1, arm, t, ["open"] * 3, None)

            j = reference.chosen(arm)[i]
            end = frame(FOLLOW)
            if j < 0:
                assert frame(WEEK_END)["question"] is None and end["memory"] is None
                continue
            checkpoint = frame(217)
            assert checkpoint["question"]["at"] == SLOTS[j]
            assert checkpoint["question"]["confirmed72"] == bool(observed.short[i, j])
            for row, code in ((frame(WEEK_END), observed.week[i, j]), (end, observed.later[i, j])):
                assert (row["memory"]["value"] if row["memory"] else None) == (
                    REPLIES[code] if code else None
                )
            assert (end["follow"]["advice"] == "suggest") == bool(observed.shadow[i, j])
    print("Batch and demonstration agree for", len(ARMS) * len(cases), "branches")


def cases(model):
    assert DIAGNOSTIC_SEED not in population.SEEDS + population.PILOT
    panel, y = population.generate(population.Design(DIAGNOSTIC_SEED).split("dev_new"))
    trials = []
    for i in SAMPLES:
        assert not panel.gate[i].any()
        trials.append(
            dict(
                member="UV"[int(panel.member[i])],
                x=panel.x[i].tolist(),
                assigned=int(panel.randomized[i]),
                delivery=y.delivery[i].tolist(),
                reply=y.reply[i].tolist(),
                lag=y.lag[i].tolist(),
                fault=y.fault[i].tolist(),
                revoke=int(y.revoke[i]),
                replace=int(y.replace[i]),
                unsafe=int(y.unsafe[i]),
                survey=y.ratings[i].tolist(),
            )
        )
    compare(model, trials, panel, y)
    return trials


def pack(root, dest):
    study = ledger.Study(root, False)
    output = run.verify(study)
    selection = ledger.read(root / "selection.json")["selection"]
    costs = [ledger.read(root / "dev" / str(s) / "cost.json")["measurement"] for s in study.seeds]
    timing = {
        arm: {
            key: statistics.median(c["single"][arm][key] for c in costs)
            for key in ("median_us", "p95_us")
        }
        for arm in costs[0]["single"]
    }
    report = dict(
        experiment="asking",
        selection=selection,
        groups=output,
        seeds=study.seeds,
        model_seed=study.seeds[0],
        examples_seed=DIAGNOSTIC_SEED,
        examples=len(SAMPLES),
        timing=timing,
        validated=sum(r["decisions"] for r in costs),
        max_error=max(r["max_error"] for r in costs),
        sha256={
            k: ledger.fingerprint(root / (k + ".json"))
            for k in ("selection", "commitments", "completed")
        },
    )
    model = ledger.read(root / "dev" / str(study.seeds[0]) / "model.json.gz")
    example = dict(seed=study.seeds[0], model=model, cases=cases(model))
    return {
        name: ledger.write(dest / (name + ".json.gz"), x)
        for name, x in (("study", report), ("examples", example))
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(pack(args.root, args.out))
