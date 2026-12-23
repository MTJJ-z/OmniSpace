"""End-to-end reproducible research pipeline. Only 'evaluate' and 'all' open final data."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import heads, policies
from .assessment import final_scores, measure
from .develop import develop
from .protocol import finish, lock, unlock, verify
from .seal import DEFAULT, SEEDS, development, read_json, write_json
from .train import VALIDATION


def policy_stage(root, pilot):
    if (root / "selection.json").exists():
        raise PermissionError("已锁定")
    seeds = SEEDS[:1] if pilot else SEEDS
    validation = read_json(root / "validation.json")
    data = {p: development(root, p) for p in VALIDATION}
    _, _, quotas, _ = measure(root, validation["models"], data, use_cache=True)
    write_json(root / "dev-same-budget.json", quotas)
    heads.run(root, seeds)
    policies.develop(root)


def run(root, stage="develop", pilot=False):
    if stage in ("develop", "all"):
        develop(root, pilot)
    if stage in ("policy", "develop", "all"):
        policy_stage(root, pilot)
    if stage in ("lock", "all"):
        lock(root, pilot)
    if stage in ("evaluate", "all"):
        if read_json(root / "selection.json")["pilot"] != pilot:
            raise ValueError("实验类型不一致")
        plan, parts = unlock(root)
        final_scores(root, parts, plan)
        finish(root)
    if stage in ("verify", "evaluate", "all"):
        report = verify(root)
        print("Verified reports", report["selected"], report["splits"], flush=True)
        return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "stage",
        choices=("develop", "policy", "lock", "evaluate", "verify", "all"),
        nargs="?",
        default="develop",
    )
    cli.add_argument("--root", type=Path, default=DEFAULT)
    cli.add_argument("--pilot", action="store_true")
    args = cli.parse_args()
    run(args.root, args.stage, args.pilot)
