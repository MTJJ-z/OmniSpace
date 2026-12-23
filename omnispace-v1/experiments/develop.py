"""One command for data, training and validation. This command never unlocks final testing."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path

from .audit import audit
from .compare import CANDIDATES, compare
from .occlusion import develop as ablations
from .population import Design
from .seal import DEFAULT, SEEDS, seal, verify_manifest
from .train import run


def develop(root, pilot=False):
    if any((root / x).exists() for x in ("selection.json", "opened.json")):
        raise PermissionError("已封版，请换新的输出目录")
    if pilot and root == DEFAULT:
        raise ValueError("冒烟实验必须另用目录")
    design = Design(22, 8, 104729) if pilot else Design()
    if not (root / "splits").exists():
        seal(root, design)
    if verify_manifest(root)["design"] != asdict(design):
        raise ValueError("目录中的数据与参数不匹配")
    seeds = SEEDS[:1] if pilot else SEEDS
    run(root, CANDIDATES, seeds, epochs=2 if pilot else 12, batch=192)
    result = compare(root, seeds)
    audit(root)
    ablations(root)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    cli.add_argument("--pilot", action="store_true")
    args = cli.parse_args()
    develop(args.root, args.pilot)
