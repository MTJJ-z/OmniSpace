"""New households and time windows. Never read the main experiment directory."""

from __future__ import annotations

from contextlib import redirect_stdout
from dataclasses import asdict
from io import StringIO
from pathlib import Path

from .. import seal
from ..population import Design

# Independent simulator seeds. Household k only reuses its own past.
SEEDS = (4000037, 4001017, 4007027, 4008059, 4010053)
PILOTS = (6000161, 6002057)
DEV = ("fit", "cal", "val_time", "val_unseen")
TEST = ("test_time", "test_unseen")


def designs(pilot=False):
    if pilot:
        return [Design(60, 24, seed) for seed in PILOTS]
    return [Design(640, 224, seed) for seed in SEEDS]


def folder(root, design):
    return Path(root) / f"cohort-{design.seed}"


def prepare(root, pilot=False):
    if not __debug__:
        raise RuntimeError("需启用断言")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    plan = [asdict(d) for d in designs(pilot)]
    p = root / "cohorts.json"
    if p.exists():
        if seal.read_json(p)["cohorts"] != plan:
            raise ValueError("运行目录的人群方案已锁定")
    else:
        if list(root.iterdir()):
            raise ValueError("请选择空目录")
        seal.write_json(p, dict(cohorts=plan, pilot=pilot))
    for design in designs(pilot):
        target = folder(root, design)
        if not (target / "splits").exists():
            with redirect_stdout(StringIO()):
                seal.seal(target, design)
        manifest = seal.verify_manifest(target)
        if manifest["design"] != asdict(design) or sorted(manifest["partitions"]) != sorted(
            [*DEV, *TEST]
        ):
            raise ValueError("切分不符")
        print("sealed", design.seed, seal.digest(target / "splits/manifest.json"), flush=True)


def subset(raw):
    # No simulated latent state or auxiliary results at inference. Family/day
    # define the offline review quota and paired resampling only.
    return {k: raw[k] for k in ("x", "y", "action", "home", "day")}


def development(target, part):
    if part not in DEV:
        raise PermissionError("不能用最终数据进行开发")
    if part in ("fit", "cal"):
        return seal.development(target, part)
    return subset(seal.development(target, part))


def final(target, part):
    if part not in TEST:
        raise PermissionError("最终评估只允许测试分区")
    return subset(seal.evaluation(target, part))
