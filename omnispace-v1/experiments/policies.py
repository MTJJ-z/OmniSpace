"""Independent policy comparison. Estimates never turn into permissions or observations."""

from __future__ import annotations

import argparse
from pathlib import Path
from time import perf_counter

import numpy as np

from omni.preference import COVERAGE_MARGIN, hypothesize
from omni.series import INTENT

from .heads import forecasts
from .inquiries import ARMS, path
from .metrics import task_score
from .seal import DEFAULT, development, write_json
from .train import VALIDATION


def compare_policy(sessions, head=None, *, use_memory=True):
    if head is not None and len(head) != len(sessions):
        raise ValueError("相同观测的结果数不一致")
    scores = []
    candidates = []
    recommended = []
    for i, episode in enumerate(sessions):
        props = dict(zip(INTENT, head[i], strict=True)) if head is not None else None
        preference = episode.memory if use_memory else None
        estimate = hypothesize(*episode.history, preference, eligible=episode.eligible, proposed=props)
        scores.append([estimate.goal, estimate.value, estimate.delay10])
        candidates.append(estimate.review)
        recommended.append(use_memory and episode.suggested)
    return np.array(scores), np.asarray(candidates), np.asarray(recommended)


def classified(y, p):
    result = task_score(y, p)
    available = np.isfinite(y)
    certain = (np.abs(p - 0.5) >= COVERAGE_MARGIN) & available
    n = int(certain.sum())
    result.update(
        decided=n,
        unknown=int(available.sum() - n),
        coverage=n / result["n"] if result["n"] else None,
        accuracy_on_decided=float(np.mean((p[certain] >= 0.5) == y[certain])) if n else None,
    )
    return result


def detection(y, flag):
    seen = np.isfinite(y)
    answer = y[seen].astype(bool)
    selected = flag[seen]
    ok = int((answer & selected).sum())
    return {
        "n": len(answer),
        "positives": int(answer.sum()),
        "candidate": int(selected.sum()),
        "tp": ok,
        "tn": int((~answer & ~selected).sum()),
        "fp": int((~answer & selected).sum()),
        "fn": int((answer & ~selected).sum()),
        "precision": ok / int(selected.sum()) if selected.any() else None,
        "recall": ok / int(answer.sum()) if answer.any() else None,
    }


def grade(data, output):
    """Only this scorer sees retrospective, latent and unanswered outcomes."""
    p, flags, advice = output
    y = data["y"][:, -len(INTENT) :]
    declared = {
        k: classified(truth, prediction) for k, truth, prediction in zip(INTENT, y.T, p.T, strict=True)
    }
    eligible = data["eligible"].astype(bool)
    if np.any((flags | advice) & ~eligible):
        raise ValueError("未满足前置条件")
    # The simulator's positive stress target is both prompt shutoff AND
    # a welcome reminder. A helpful reminder alone does not identify intent.
    latent = (data["oracle_goal"] & data["oracle_value"]).astype(float)
    paired = y[:, 0] * y[:, 1]
    verified_goal = y[:, 0]
    stress = {}
    for group, mask in (
        ("all", np.ones(len(data["x"]), bool)),
        ("rare", data["rare"] == 1),
        ("shift", data["shifted"] == 1),
        ("unknown_member", data["member"] < 0),
    ):
        usable = eligible & mask
        stress[group] = {
            "goal": classified(data["oracle_goal"][mask], p[mask, 0]),
            "value": classified(data["oracle_value"][mask], p[mask, 1]),
            "review": detection(latent[usable], flags[usable]),
            "shadow": detection(latent[usable], advice[usable]),
        }
    return {
        "declared": declared,
        "review_on_both_declared": detection(paired[eligible], flags[eligible]),
        "review_on_confirmed_goal": detection(verified_goal[eligible], flags[eligible]),
        "shadow_on_confirmed_goal": detection(verified_goal[eligible], advice[eligible]),
        "synthetic_oracle": stress,
        "all_candidates": int(flags.sum()),
        "shadow_reminders": int(advice.sum()),
        "sent": 0,
        "commands": 0,
    }


def evaluate_policies(root, parts):
    outputs = forecasts(root, parts)
    report = {}
    for key, part in parts.items():
        trials = {}
        for arm in ARMS:
            start = perf_counter()
            exposure, cost = path(part, key, arm)
            cost["ms_per_row"] = (perf_counter() - start) * 1000 / len(exposure)
            np.testing.assert_array_equal([e.eligible for e in exposure], part["eligible"])
            specs = {"agent": [(None, False)], "memory": [(None, True)]}
            for method, traces in outputs.items():
                specs["memory+" + method] = [(d[key], True) for d in traces]
                specs[method] = [(d[key], False) for d in traces]
            methods = {}
            for name, versions in specs.items():
                results = []
                for head, store in versions:
                    start = perf_counter()
                    prediction = compare_policy(exposure, head, use_memory=store)
                    ms = (perf_counter() - start) * 1000 / len(exposure)
                    result = grade(part, prediction)
                    result["ms_per_row_excluding_model"] = ms
                    if store and result["shadow_reminders"] != cost["shadow_reminders"]:
                        raise ValueError("预测头改变提醒许可")
                    results.append(result)
                methods[name] = results
            trials[arm] = {"inquiries": cost, "methods": methods}
            print(
                key,
                arm,
                cost["unique_confirmations"],
                "/",
                cost["attempts"],
                "late",
                cost["late_outside"],
                "shadow",
                cost["shadow_reminders"],
                flush=True,
            )
        report[key] = {
            "matched": len({v["inquiries"]["attempts"] for v in trials.values()}) == 1,
            "arms": trials,
        }
    return report


def develop(root):
    if (root / "opened.json").exists():
        raise PermissionError("已开封")
    data = {k: development(root, k) for k in VALIDATION}
    report = evaluate_policies(root, data)
    write_json(root / "dev-policy.json", report)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=DEFAULT)
    develop(cli.parse_args().root)
