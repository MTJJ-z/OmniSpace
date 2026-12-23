"""Rebuildable, process-checked split manifest. A tamper check, not a secrecy mechanism."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

import numpy as np

from omni.series import REVISION, TASKS

from .population import Design, population

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "runs/study"
DEV = ("fit", "cal", "val_time", "val_unseen")
TEST = ("test_time", "test_unseen")
SEEDS = (37, 157, 773, 1187, 2909)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def source_ids():
    return {f: digest(ROOT / f) for f in ("experiments/population.py", "omni/series.py")}


def write_json(path, record):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(record, sort_keys=True, allow_nan=False, indent=2, ensure_ascii=False),
        encoding="utf8",
    )
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_bytes())


def inspect_design(data):
    homes = {part: set(map(int, v["home"])) for part, v in data.items()}
    warm = homes["fit"]
    cold = homes["val_unseen"] | homes["test_unseen"]
    assert not homes["val_unseen"] & homes["test_unseen"] and not cold & warm
    assert warm == homes["cal"] == homes["val_time"] == homes["test_time"]
    seen = set()
    for d in data.values():
        ids = list(zip(d["home"].tolist(), d["day"].tolist(), strict=True))
        assert len(set(ids)) == len(ids) and not seen.intersection(ids)
        seen.update(ids)
    for before, after in (
        ("fit", "cal"),
        ("cal", "val_time"),
        ("val_time", "test_time"),
        ("val_unseen", "test_unseen"),
    ):
        assert data[before]["day"].max() < data[after]["day"].min()


def seal(root, design=None):
    design = design or Design()
    folder = root / "splits"
    folder.mkdir(parents=True, exist_ok=False)
    arrays = population(design)
    inspect_design(arrays)
    manifest = {
        "design": asdict(design),
        "seeds": list(SEEDS),
        "inputs": REVISION,
        "tasks": list(TASKS),
        "sources": source_ids(),
        "partitions": {},
    }
    for part, data in arrays.items():
        path = folder / (part + ".npz")
        with path.open("xb") as file:
            np.savez_compressed(file, **data)
        path.chmod(0o400)
        manifest["partitions"][part] = {
            "sha256": digest(path),
            "count": len(data["day"]),
            "families": int(len(np.unique(data["home"]))),
            "time_days": [int(data["day"].min()), int(data["day"].max())],
        }
    write_json(folder / "manifest.json", manifest)
    print(json.dumps(manifest, indent=2), flush=True)
    return manifest


def verify_manifest(root):
    manifest = read_json(root / "splits/manifest.json")
    if (
        manifest["sources"] != source_ids()
        or manifest["inputs"] != REVISION
        or manifest["tasks"] != list(TASKS)
    ):
        raise ValueError("数据定义已变，请使用新的运行目录")
    return manifest


def _load(root, part):
    manifest = verify_manifest(root)
    path = root / "splits" / (part + ".npz")
    if digest(path) != manifest["partitions"][part]["sha256"]:
        raise ValueError("切分校验失败")
    with np.load(path, allow_pickle=False) as data:
        return {k: data[k] for k in data.files}


def development(root, part):
    if part not in DEV:
        raise PermissionError("开发阶段只可读取训练、校准、验证分区")
    data = _load(root, part)
    if part in ("fit", "cal"):
        # The trainer receives no simulated latent truths or family identifiers.
        return {k: data[k] for k in ("x", "y", "action")}
    return data


def evaluation(root, part):
    if part not in TEST:
        raise ValueError("非最终分区")
    gate = read_json(root / "opened.json")
    lock = root / "selection.json"
    if digest(lock) != gate["selection"] or digest(root / "splits/manifest.json") != gate["manifest"]:
        raise PermissionError("选型或切分已改变")
    return _load(root, part)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    cli.add_argument("--pilot", action="store_true")
    args = cli.parse_args()
    if args.pilot and args.root == DEFAULT:
        raise ValueError("冒烟实验必须使用独立目录")
    seal(args.root, Design(22, 8, 104729) if args.pilot else Design())


if __name__ == "__main__":
    main()
