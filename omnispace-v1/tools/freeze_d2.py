"""Pack a small sequential demo only after the final study and simulator checks."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from experiments.asking.ledger import arrays, fingerprint, put, read, write
from experiments.d2 import ledger, models, population, score
from omni.d2 import REQUIRED, SLOTS
from omni.d2_policy import ARMS, decide

HOMES = 32


def verify_person(panel, plan, model, i):
    """The scalar app must make exactly the decisions frozen before outcomes."""
    for k in ARMS:
        chosen = -1
        for j in range(SLOTS):
            answer = decide(
                model, k, panel.x[i, j].tolist(), REQUIRED, j, int(panel.uniform[i]), used=chosen >= 0
            )
            if answer["reason"] == "no_model":
                raise ValueError("本机推理失败")
            if answer["pick"]:
                chosen = j
            if "raw" in answer:
                raw = answer["raw"]
                np.testing.assert_allclose(
                    [raw["quiet"], raw["remind"], raw["helpful"]],
                    [plan.q0[i, j], plan.q1[i, j], plan.appraisal[i, j]],
                    rtol=0,
                    atol=1e-10,
                )
        if chosen != plan.pick(k)[i]:
            raise ValueError("逐步决策与评估记录不符")


def samples(study, seed, dest):
    model = study.checked(f"models/{seed}.json.gz")
    spec = read(model)
    part = "test_new"
    panel = study.load(seed, part, "context")
    name = f"plans/{seed}/{part}.npz"
    plan = models.Plan(**arrays(study.checked(name), study.receipts[name]))
    score.validate(panel, plan)
    log = study.load(seed, part, "log")
    population.check_log(panel, log)
    truth = study.load(seed, part, "truth")
    population.check_oracle(log, truth)
    cards = []
    for i in range(0, 2 * HOMES, 2):
        verify_person(panel, plan, spec, i)
        episodes = []
        for j in range(SLOTS):
            y = log.rating[i, j]
            # Never export simulator-only appraisal, survey or underlying goal.
            episodes.append(
                dict(
                    x=panel.x[i, j].tolist(),
                    probability=float(log.propensity[i, j]),
                    assigned=bool(log.assigned[i, j]),
                    route=int(log.route[i, j]),
                    time=log.timing[i, j].tolist(),
                    rating=int(y) if np.isfinite(y) else None,
                    hours=int(log.hours[i, j]) if np.isfinite(y) else None,
                    branch=dict(
                        quiet=truth.quiet[i, j].tolist(),
                        remind=truth.remind[i, j].tolist(),
                        route=int(truth.route[i, j]),
                    ),
                )
            )
        cards.append(dict(model=seed, uniform=int(panel.uniform[i]), episodes=episodes))
    return cards, put(dest / f"model-{seed}.json.gz", model.read_bytes())


def export(root, dest):
    study = ledger.Study(root, False)
    study.verify()
    hashes = {}
    stacks = []
    # Rotate the first batch for an example with a visible difference.
    # No home is selected or dropped on the basis of an appraisal.
    for seed in study.seeds[1:] + study.seeds[:1]:
        sample, token = samples(study, seed, dest)
        hashes[f"model-{seed}"] = token
        stacks.append(sample)
    cards = [c for row in zip(*stacks, strict=True) for c in row]

    def save(name, data):
        hashes[name] = write(dest / (name + ".json.gz"), data)

    save("cases", cards)
    observed = read(study.checked("observed.json"))
    oracle = read(study.checked("oracle.json"))
    for part in population.TEST:
        save(part, dict(observed=observed[part], simulation=oracle[part]))
    markers = {key: fingerprint(root / f"locked-{key}.json") for key in ledger.STAGES}
    save(
        "study",
        dict(
            simulated=True,
            selection=read(study.checked("selection.json")),
            examples=len(cards),
            slots=SLOTS,
            cohorts=list(population.TEST),
            arms=list(ARMS),
            observed=fingerprint(study.checked("observed.json")),
            oracle=fingerprint(study.checked("oracle.json")),
            locked=markers,
            runtime=study.version["runtime"],
            seeds=study.seeds,
        ),
    )
    study.verify()
    token = write(dest / "manifest.json", hashes)
    print(
        "Reviewed",
        len(cards),
        "profiles",
        len(cards) * SLOTS,
        "opportunities",
        len(cards) * SLOTS * len(ARMS),
        "policy steps",
    )
    print("manifest", token)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("runs/d2"))
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    export(args.root, args.out)
