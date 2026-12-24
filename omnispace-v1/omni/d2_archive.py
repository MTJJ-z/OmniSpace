"""Time-limited projections of a synthetic D2 trial. No write or notification API."""

from __future__ import annotations

import gzip
import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from . import d2, d2_policy

ROOT = Path(__file__).resolve().parents[1] / "data/d2"
MANIFEST = "8981a14c6bf0f12b447972d7beef56e09170aba1efe4172789e7fde16e4b8a2c"
END = d2.RATING_HOURS * 60
# -1 represents an unanswered decision exactly at 21:05; 0 is its first receipt.
OPENING = -5
PENDING = -1
FIELDS = {"item", "prior", "arm", "peer", "gate", "choice", "minute", "compare"}
TOKENS = (*d2.ACTIONS, *d2.REASONS[1:])


def _read(name, expected):
    try:
        raw = (ROOT / name).read_bytes()
    except OSError as exc:
        raise ValueError("缺少本地复查试验文件") from exc
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("复查试验文件校验失败")
    return raw


@lru_cache(maxsize=13)
def _archive(name):
    checks = json.loads(_read("manifest.json", MANIFEST))
    if name not in checks:
        raise ValueError("没有这份实验记录")
    return json.loads(gzip.decompress(_read(name + ".json.gz", checks[name])))


def route(parts):
    if not parts:
        return deepcopy(_archive("study"))
    if len(parts) == 1 and parts[0] in _archive("study")["cohorts"]:
        return deepcopy(_archive(parts[0]))
    raise ValueError("复查组无效")


def _validate(data):
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise ValueError("复查参数不完整")
    index = data["item"]
    if type(index) is not int or not 1 <= index <= _archive("study")["examples"]:
        raise ValueError("片段编号无效")
    if any(data[k] not in d2_policy.ARMS for k in ("arm", "peer")):
        raise ValueError("策略无效")
    history = data["prior"]
    if (
        type(history) is not list
        or len(history) >= d2.SLOTS
        or any(k not in TOKENS for k in history)
        or history.count("remind") > 1
    ):
        raise ValueError("此前选择不符合一次预算")
    choice = data["choice"]
    block = data["gate"]
    cursor = data["minute"]
    reveal = data["compare"]
    if block not in d2.REASONS or choice not in (None, *d2.ACTIONS):
        raise ValueError("本次门槛或选择无效")
    if choice == "remind" and ("remind" in history or block != "open"):
        raise ValueError("当前不能模拟提醒")
    if (
        type(cursor) is not int
        or not (cursor == OPENING or PENDING <= cursor <= END)
        or (cursor < 0) != (choice is None)
        or type(reveal) is not bool
        or (reveal and cursor != END)
    ):
        raise ValueError("先做出选择并走到 72 小时，才能查看双分支")
    if block != "open" and (cursor not in (OPENING, PENDING, END) or (reveal and len(history) < 3)):
        raise ValueError("改变现场后没有可以核对的轨迹")


def trace(times, minute):
    """Observed half-open intervals. 120 is a censoring boundary, not a shutdown."""
    point = min(d2.FOLLOW, minute)
    events = [dict(minute=0, on=True)]
    for t, on in zip(times, (False, True, False), strict=True):
        if t <= point and t < d2.FOLLOW:
            events.append(dict(minute=t, on=on))
    elapsed = sum(min(point, t) * sign for t, sign in zip(times, (1, -1, 1), strict=True))
    return dict(
        events=events,
        through=point,
        elapsed=elapsed,
        current=events[-1]["on"] if minute < d2.FOLLOW else None,
    )


def _record(episode, minute, choice):
    actual = d2.ACTIONS[episode["assigned"]]
    threshold = episode["probability"]
    delivery = d2.DELIVERY[episode["route"]]
    rating = episode["rating"]
    delay = episode["hours"]
    visible = d2.label(delivery, {1: "helpful", -1: "bothered"}.get(rating), delay, minute // 60)
    state = delivery
    if delivery in ("delivered", "read"):
        state = "answered" if visible else "unanswered"
    return dict(
        choice=actual,
        matched=actual == choice,
        probability=threshold if episode["assigned"] else 1 - threshold,
        delivery=delivery,
        branch=state,
        feedback=dict(hour=delay, rating=visible) if visible else None,
        observed=trace(episode["time"], minute),
    )


def _compare(row):
    branch = row["branch"]
    quiet = trace(branch["quiet"], END)
    remind = trace(branch["remind"], END)
    return dict(
        quiet=quiet,
        remind=remind,
        delivery=d2.DELIVERY[branch["route"]],
        reduction=quiet["elapsed"] - remind["elapsed"],
    )


def _advice(card, arm, gates):
    try:
        model = _archive(f"model-{card['model']}") if arm in d2_policy.MODELS else None
    except ValueError:
        model = None
    chosen = None
    unavailable = False
    for i, why in enumerate(gates):
        facts = d2.REQUIRED.copy()
        if why != "open":
            facts[why] = None
        candidate = d2_policy.decide(
            model, arm, card["episodes"][i]["x"], facts, i, card["uniform"], used=chosen is not None
        )
        if candidate["reason"] == "no_model":
            unavailable = True
        if candidate["pick"]:
            chosen = i
    if unavailable:
        return dict(arm=arm, selected=None, pick=False, reason="no_model")
    raw = candidate.pop("raw", None)
    if raw:
        # Keep the two state regressions and conditional appraisal distinct.
        prefix = "linear_" if arm == "linear" else ""
        candidate["minutes"] = {k: raw[prefix + k] for k in ("quiet", "remind")}
        if arm in ("aware", "appraisal"):
            candidate["helpful_if_rated"] = raw["helpful"]
    return dict(arm=arm, selected=chosen, **candidate)


def _end(card, gates, selected, suggestions):
    rows = []
    for i, reason in enumerate(gates):
        item = dict(slot=i, gate=reason)
        if reason == "open":
            pair = _compare(card["episodes"][i])
            item.update(
                quiet=pair["quiet"]["elapsed"],
                remind=pair["remind"]["elapsed"],
                reduction=pair["reduction"],
                delivery=pair["delivery"],
            )
        rows.append(item)

    def summary(arm, index, valid=True):
        if not valid:
            return dict(arm=arm, selected=None, reduction=None)
        return dict(
            arm=arm, selected=index, reduction=rows[index]["reduction"] if index is not None else 0
        )

    paths = [summary("you", selected)]
    for entry in suggestions:
        paths.append(summary(entry["arm"], entry["selected"], entry["reason"] != "no_model"))
    return dict(rows=rows, choices=paths)


def play(data):
    """Project a disposable, prefix-only exercise. Earlier user choices never relabel a log."""
    _validate(data)
    index = data["item"]
    history = data["prior"]
    i = len(history)
    minute = data["minute"]
    choice = data["choice"]
    block = data["gate"]
    selected = history.index("remind") if "remind" in history else i if choice == "remind" else None
    result = dict(
        item=index, slot=i, minute=minute, selected=selected, simulated=True, commands=0, sent=0
    )
    if minute == OPENING:
        return result
    card = _archive("cases")[index - 1]
    episode = card["episodes"][i]
    gates = ["open" if v in d2.ACTIONS else v for v in history] + [block]
    result.update(gate=block, choice=choice)
    private = block in ("known_member", "trial_consent", "same_binding")
    # A changed room invalidates the historical outcomes for this exercise.
    # Do not replace them with a forecast or carry a private profile across a new binding.
    if private:
        result["selected"] = None
        return result
    result["prior"] = history.copy()
    suggestions = [_advice(card, data[k], gates) for k in ("arm", "peer")]
    if block == "open":
        result.update(signals=dict(zip(d2.FEATURES, episode["x"], strict=True)), advice=suggestions)
        if minute >= 0:
            result["record"] = _record(episode, minute, choice)
        if data["compare"]:
            result["pair"] = _compare(episode)
    if data["compare"] and i == d2.SLOTS - 1:
        result["summary"] = _end(card, gates, selected, suggestions)
    return result
