"""Non-secret integrity checks. A fresh output directory is required per experiment."""

from __future__ import annotations

import json
import sys

import numpy as np
import sklearn

from .. import seal
from . import compare, domains, models

SOURCES = [
    "omni/light.py",
    "omni/rare.py",
    "omni/series.py",
    "experiments/seal.py",
    "experiments/views.py",
    "experiments/population.py",
    "experiments/baselines.py",
    "experiments/rare/__init__.py",
    *[
        "experiments/rare/" + file + ".py"
        for file in ("models", "domains", "metrics", "compare", "run", "stopping", "locked", "__main__")
    ],
]


def freeze_file(path, value):
    with path.open("x", encoding="utf8") as sink:
        json.dump(value, sink, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
        sink.write("\n")
    path.chmod(0o400)


def inputs(root, pilot):
    plan = domains.designs(pilot)
    data = seal.read_json(root / "cohorts.json")
    if data["pilot"] != pilot or data["cohorts"] != [domains.asdict(d) for d in plan]:
        raise ValueError("实验人群变更")
    sources = {k: seal.digest(seal.ROOT / k) for k in SOURCES}
    manifests = {}
    training = {}
    for d in plan:
        target = domains.folder(root, d)
        meta = seal.verify_manifest(target)
        if meta["design"] != domains.asdict(d):
            raise ValueError("家庭或时间窗口变化")
        manifests[str(d.seed)] = seal.digest(target / "splits/manifest.json")
        for part in domains.DEV:
            source = target / f"splits/{part}.npz"
            if seal.digest(source) != meta["partitions"][part]["sha256"]:
                raise ValueError("开发数据变化")
        for artifact in ("cost.json", "models.json.gz"):
            key = target / artifact
            training[str(key.relative_to(root))] = seal.digest(key)
    return {
        "pilot": pilot,
        "sources": sources,
        "versions": [sys.version.split()[0], np.__version__, sklearn.__version__],
        "cohorts": data,
        "manifests": manifests,
        "models": training,
        "validation": seal.digest(root / "validation.json"),
        "candidates": list(models.CANDIDATES),
    }


def decision(root, pilot):
    now = inputs(root, pilot)
    if now != seal.read_json(root / "development.json"):
        raise ValueError("开发证据发生变化")
    report = seal.read_json(root / "validation.json")
    choice = compare.choice(report["val_time"]["overall"], report["val_unseen"]["overall"])
    if choice != report["choice"]:
        raise ValueError("选择不符")
    return dict(development=seal.digest(root / "development.json"), choice=choice, **now)


def lock(root, pilot):
    if (root / "opened.json").exists():
        raise PermissionError("已经开封")
    freeze_file(root / "selection.json", decision(root, pilot))
    print("locked", seal.digest(root / "selection.json"), flush=True)


def preflight(root, pilot):
    if not __debug__:
        raise RuntimeError("核验须启用断言")
    selection = seal.read_json(root / "selection.json")
    if selection != decision(root, pilot):
        raise PermissionError("选择记录或源码已变更")
    return selection


def open_once(root, pilot):
    selection = preflight(root, pilot)
    # No final split is loaded or hashed before this point after sealing.
    lock_hash = seal.digest(root / "selection.json")
    freeze_file(root / "opened.json", {"selection": lock_hash})
    for d in domains.designs(pilot):
        target = domains.folder(root, d)
        freeze_file(target / "selection.json", {"parent": lock_hash, "cohort": d.seed})
        freeze_file(
            target / "opened.json",
            {
                "selection": seal.digest(target / "selection.json"),
                "manifest": selection["manifests"][str(d.seed)],
            },
        )
    return selection["choice"]["selected"]


def completion(root, pilot):
    selection = preflight(root, pilot)
    lock_hash = seal.digest(root / "selection.json")
    if seal.read_json(root / "opened.json") != {"selection": lock_hash}:
        raise PermissionError("开封记录错误")
    for d in domains.designs(pilot):
        target = domains.folder(root, d)
        if seal.read_json(target / "selection.json") != {"parent": lock_hash, "cohort": d.seed}:
            raise PermissionError("批次选择记录错误")
        if seal.read_json(target / "opened.json") != {
            "selection": seal.digest(target / "selection.json"),
            "manifest": selection["manifests"][str(d.seed)],
        }:
            raise PermissionError("批次开封记录错误")
    final = seal.read_json(root / "results.json")
    if final["selected"] != selection["choice"]["selected"]:
        raise ValueError("测评与锁定选择不符")
    for part in domains.TEST:
        overall = compare.summarize(final[part]["cohorts"])
        if overall != final[part]["overall"]:
            raise ValueError("合计不符")
        for v in overall.values():
            r = v["review"]
            if (
                r["slots"] != (v["missing"] + v["known"]) // 7
                or r["slots"] != r["tp"] + r["fp"] + r["missed_evidence"]
            ):
                raise ValueError("复核预算或缺测统计有误")
            if (
                r["reopened_hits"] + r["uninterrupted_hits"] != r["tp"]
                or r["fn"] + r["tp"] != v["positives"]
            ):
                raise ValueError("命中统计有误")
    return {
        "selection": lock_hash,
        "results": seal.digest(root / "results.json"),
        "selected": final["selected"],
    }


def verify(root, pilot):
    value = completion(root, pilot)
    if value != seal.read_json(root / "completed.json"):
        raise ValueError("最终报告已变化")
    print("verified", value, flush=True)
