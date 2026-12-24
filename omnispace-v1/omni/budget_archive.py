"""Equal-cost stress test. Public tables are aggregate. Cards reveal only a prefix."""

from __future__ import annotations

import gzip
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from . import d2, d2_archive, d2_policy

ROOT = Path(__file__).resolve().parents[1] / "data" / "eligible"
MANIFEST = "cc58c57308f375b19d95f913c295f0f877a04c837884e8b6cfdd4420106186ef"
GROUPS = ("new", "later", "busy", "shift", "null")
MODES = ("eligible", "calendar", "by_four")
EXAMPLES = 160


def _checked(path, expected):
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError("缺少机会对照记录") from exc
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("机会对照文件校验失败")
    return raw


@lru_cache(maxsize=15)
def _archive(name):
    index = json.loads(_checked(ROOT / "index.json", MANIFEST))
    if name not in index["files"]:
        raise ValueError("无此对照组")
    return json.loads(gzip.decompress(_checked(ROOT / (name + ".json.gz"), index["files"][name])))


def _decision(arm, model, x, slot, uniform):
    try:
        weights = d2_archive._archive(f"model-{model}") if arm in d2_policy.MODELS else None
        result = d2_policy.decide(weights, arm, x, d2.REQUIRED, slot, uniform)
    except ValueError:
        return dict(pick=False, reason="no_model")
    return {k: v for k, v in result.items() if k != "raw"}


def play(card, arm, through):
    """Online state machine. No lookup of log, simulation or later veto."""
    if arm not in d2_policy.ARMS or type(through) is not int or not 0 <= through <= 64:
        raise ValueError("复查参数无效")
    taken = {k: None for k in MODES}
    events = []
    count = 0
    failed = False
    for i in range(through):
        if count == d2.SLOTS or i >= len(card["steps"]):
            raise ValueError("不能越过第四次合格复查")
        raw = card["steps"][i]
        reason = raw["gate"]
        if reason not in d2.REASONS:
            raise ValueError("拦截原因无效")
        allowed = reason == "open"
        item = dict(index=i + 1, gate=reason)
        if allowed:
            if not d2_policy.inputs(raw.get("values")):
                raise ValueError("缺少当次输入")
            item["signals"] = dict(zip(d2.FEATURES, raw["values"], strict=True))
        steps = {}
        for mode in MODES:
            if taken[mode] is not None:
                step = dict(pick=False, reason="spent")
            elif mode != "eligible" and i >= d2.SLOTS:
                step = dict(pick=False, reason="ended")
            elif not allowed:
                step = dict(pick=False, reason="blocked")
            elif failed:
                step = dict(pick=False, reason="no_model")
            else:
                slot = i if mode == "calendar" else count
                step = _decision(arm, card["model"], raw["values"], slot, card["uniform"])
                if step["reason"] == "no_model":
                    failed = True
                if step["pick"]:
                    taken[mode] = i + 1
            steps[mode] = step
        count += int(allowed)
        events.append(item | dict(passed=count, decisions=steps))
    private = bool(events and events[-1]["gate"] in {"trial_consent", "known_member", "same_binding"})
    for earlier in events[:-1]:
        earlier.pop("signals", None)
    if private:
        # Only anonymous review counts and reasons remain until the next authorised scene.
        events = [{k: e[k] for k in ("index", "gate", "passed")} for e in events]
    return dict(
        private=private,
        through=through,
        passed=count,
        finished=count == d2.SLOTS,
        attempts=None if private else taken,
        steps=events,
        degraded=failed,
        synthetic=True,
        sent=0,
        commands=0,
    )


def _number(value, max_value):
    if not (value.isascii() and value.isdecimal() and len(value) <= 3 and int(value) <= max_value):
        raise ValueError("无效片段或复查编号")
    return int(value)


def route(parts):
    if not parts or parts[0] not in GROUPS:
        raise ValueError("无此对照组")
    group = parts[0]
    if len(parts) == 1:
        return _archive(group + "-report")
    if len(parts) == 2 and parts[1] == "repeat":
        return _archive(group + "-repeat")
    if len(parts) == 5 and parts[1] == "step" and parts[2] in d2_policy.ARMS:
        arm = parts[2]
        item = _number(parts[3], EXAMPLES)
        if item < 1:
            raise ValueError("片段从 1 开始")
        through = _number(parts[4], 64)
        card = _archive(group + "-cases")[item - 1]
        return play(card, arm, through) | dict(group=group, arm=arm, item=item)
    raise ValueError("无此机会对照")
