"""Run or resume the paired equipment study locally."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import fit, holdout, ledger, selection

ACTIONS = ("seal", "dev", "lock", "plan", "evaluate", "verify", "all")


def execute(action, root, pilot=False):
    if not __debug__:
        raise RuntimeError("请启用断言")
    fit.setup()
    study = ledger.seal(root, pilot) if action in ("seal", "all") else ledger.Study(root, pilot)
    if action == "all":
        if (root / "complete.json").exists():
            return holdout.verify(study)
        if not (root / "selection.json").exists():
            selection.dev(study)
            selection.lock(study)
        if not (root / "plan.json").exists():
            holdout.plan(study)
        return holdout.evaluate(study)
    if action == "seal":
        return study
    return {
        "dev": selection.dev,
        "lock": selection.lock,
        "plan": holdout.plan,
        "evaluate": holdout.evaluate,
        "verify": holdout.verify,
    }[action](study)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=ACTIONS)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--pilot", action="store_true")
    options = p.parse_args()
    execute(options.action, options.root, options.pilot)
