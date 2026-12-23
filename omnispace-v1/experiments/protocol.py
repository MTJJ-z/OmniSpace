"""Seal decisions before opening evaluation, reject accidental mutation and resume safely."""

from __future__ import annotations

import json
from dataclasses import asdict

from omni.preference import COVERAGE_MARGIN

from .assessment import FRACTION
from .compare import CANDIDATES, directory, members, read_report
from .inquiries import BUDGET
from .population import Design
from .seal import ROOT, SEEDS, TEST, digest, evaluation, read_json, verify_manifest

CODE = {
    "experiments": (
        "assessment",
        "audit",
        "baselines",
        "compare",
        "develop",
        "heads",
        "inference",
        "inquiries",
        "metrics",
        "network",
        "occlusion",
        "policies",
        "population",
        "protocol",
        "seal",
        "study",
        "train",
        "views",
    ),
    "omni": ("graph", "light", "memory", "net_runtime", "preference", "series"),
}
EVIDENCE = ("audit", "validation", "heads", "dev-policy", "dev-ablations", "dev-same-budget")
FINAL_FILES = ("ablation", "details", "results", "same-budget", "heads-and-policy")


def required_code():
    return sorted(f"{folder}/{module}.py" for folder, names in CODE.items() for module in names)


def versions():
    return {key: digest(ROOT / key) for key in required_code()}


def _exclusive(path, data):
    # Creation, not replacement. A second process should stop here.
    with path.open("xb") as file:
        file.write(
            json.dumps(data, indent=2, sort_keys=True, allow_nan=False, ensure_ascii=False).encode()
        )
    path.chmod(0o400)


def validate_models(root, plan):
    audit = read_json(root / "audit.json")
    for name, state in plan.items():
        if state["mode"] not in ("raw", "calibrated"):
            raise ValueError("校准方式未定义")
        for row, seed in zip(audit[name], state["seeds"], strict=True):
            d = directory(root, name, seed)
            report = read_report(root, name, seed)
            if (
                row["seed"] != seed
                or row["model"] != report["model"]
                or digest(d / "dev.npz") != row["cache"]
                or digest(d / "report.json") != state["reports"][str(seed)]
            ):
                raise ValueError("验证结果已改变")
            if (
                not row["checks"]
                or max(max(r["max_error"], r["portable_max_error"]) for r in row["checks"]) > 4e-6
            ):
                raise ValueError("移植误差过高")


def record(root, pilot=False):
    design = Design(22, 8, 104729) if pilot else Design()
    manifest = verify_manifest(root)
    if manifest["design"] != asdict(design):
        raise ValueError("实验配置不符")
    validations = read_json(root / "validation.json")
    prefs = read_json(root / "heads.json")
    arms = read_json(root / "dev-policy.json")
    if set(validations["models"]) != set(CANDIDATES):
        raise ValueError("缺少候选")
    if not pilot and not all(v["matched"] for v in arms.values()):
        raise ValueError("验证集提问预算不相等")
    plan = {}
    for name, report in validations["models"].items():
        mode = report["mode"]
        seeds = report["seeds"]
        if seeds != list(members(name, SEEDS[:1] if pilot else SEEDS)):
            raise ValueError("种子不全")
        for s in seeds:
            item = read_report(root, name, s)
            if item.get("config") and (
                item["config"]["epochs"] != (2 if pilot else 12) or item["config"]["batch"] != 192
            ):
                raise ValueError("神经网络预算不一致")
        plan[name] = {
            "mode": mode,
            "seeds": seeds,
            "validation": report[mode]["mean"],
            "reports": {str(s): digest(directory(root, name, s) / "report.json") for s in seeds},
        }
    validate_models(root, plan)
    best = min(plan, key=lambda k: plan[k]["validation"])
    if best != validations["best"]:
        raise ValueError("排序不一致")
    return {
        "version": 1,
        "pilot": pilot,
        "manifest": digest(root / "splits/manifest.json"),
        "sources": versions(),
        "evidence": {f: digest(root / (f + ".json")) for f in EVIDENCE},
        "state": best,
        "display_seed": SEEDS[0],
        "diagnostic_head": prefs["best"],
        "candidates": plan,
        "method": {
            "parts": list(TEST),
            "state": "equal task / equal time-family split / mean across seeds",
            "continuous": "mean absolute error in minutes divided by 120",
            "binary": "Brier",
            "events": "one recorded trajectory per synthetic episode",
            "paired_resamples": 1000,
            "threshold": 0.5,
            "coverage_margin": COVERAGE_MARGIN,
            "offline_rank_fraction": FRACTION,
            "query_cap": BUDGET,
            "automated_actions": False,
            "personalization": "explicit memory only",
            "heads_use": "diagnostics only",
            "notes": "No model selects a permission or updates the facts.",
        },
    }


def lock(root, pilot=False):
    if (root / "opened.json").exists():
        raise PermissionError("评估已开启")
    plan = record(root, pilot)
    _exclusive(root / "selection.json", plan)
    print(
        "Selection", digest(root / "selection.json"), plan["state"], plan["diagnostic_head"], flush=True
    )
    return plan


def checked(root):
    plan = read_json(root / "selection.json")
    if plan != record(root, plan["pilot"]):
        raise PermissionError("配置、代码、验证依据或模型已改变")
    return plan


def unlock(root):
    plan = checked(root)
    opening = {"manifest": plan["manifest"], "selection": digest(root / "selection.json")}
    flag = root / "opened.json"
    if flag.exists():
        if read_json(flag) != opening:
            raise PermissionError("开封记录不匹配")
        if (root / "completed.json").exists():
            raise PermissionError("已评估，不重复打开测试")
    else:
        _exclusive(flag, opening)
    return plan, {p: evaluation(root, p) for p in TEST}


def results(root):
    return {
        "selection": digest(root / "selection.json"),
        "opened": digest(root / "opened.json"),
        "reports": {k: digest(root / "evaluation" / (k + ".json")) for k in FINAL_FILES},
    }


def finish(root):
    _exclusive(root / "completed.json", results(root))


def verify(root):
    checked(root)
    if read_json(root / "completed.json") != results(root):
        raise ValueError("最终报告校验失败")
    return read_json(root / "evaluation" / "results.json")
