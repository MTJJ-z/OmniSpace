"""Play counterfactual synthetic questions in disposable, member-scoped memory."""

from __future__ import annotations

import gzip
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from .ask_runtime import ARMS, FOLLOW, FOLLOW_GATES, GATES, NEVER, REPLIES, SLOTS, WINDOW, consider
from .memory import Scope, advise, answer, ask, empty_memory, lookup, revoke

SOURCE = Path(__file__).resolve().parents[1] / "data/asking"
CHECKS = {
    "study": "209c994b0dec2b489a9317b5970339cb57bc6900b3dbe4188d8cb717974a5834",
    "examples": "23ea985fbb561d1198f8dab4339029551e2257ad005336f98f4afb948742b734",
}
HOUR = 3600
DELIVERY = ("failed", "delivered", "read")


@lru_cache(maxsize=2)
def archive(name):
    if name not in CHECKS:
        raise ValueError("找不到指定实验")
    try:
        raw = (SOURCE / (name + ".json.gz")).read_bytes()
    except OSError as exc:
        raise ValueError("缺少本地询问实验文件") from exc
    if hashlib.sha256(raw).hexdigest() != CHECKS[name]:
        raise ValueError("询问实验文件校验失败")
    return json.loads(gzip.decompress(raw))


def boundary(sample, blocks, stop):
    withdrawn = sample["revoke"]
    changed = sample["replace"]
    declined = NEVER
    if stop is not None:
        withdrawn = min(withdrawn, stop)
    for t, gate in zip(SLOTS, blocks, strict=True):
        if gate == "binding":
            changed = min(changed, t)
        if gate == "no_consent":
            declined = min(declined, t)
        if gate == "revoked":
            withdrawn = min(withdrawn, t)
    return withdrawn, changed, declined


def schedule(model, sample, arm, blocks, now, bounds):
    withdrawn, changed, declined = bounds
    chosen = None
    rows = []
    for j, t in enumerate(SLOTS):
        if t > now:
            break
        gate = blocks[j]
        if withdrawn <= t:
            gate = "revoked"
        elif changed <= t:
            gate = "binding"
        elif declined <= t:
            gate = "no_consent"
        values = list(sample["x"][j]) if gate == "open" else None
        choice = consider(
            model, arm, j, values, GATES.index(gate), sample["assigned"], used=chosen is not None
        )
        # At an exact opening the choice is still a preview, with no delivered evidence.
        if choice["take"] and now > t:
            chosen = j
        rows.append(dict(at=t, gate=gate, values=values, pending=now == t, choice=choice))
    return rows, chosen


def contact(sample, scope, memory, j, now, withdrawn, changed):
    start = SLOTS[j]
    status = DELIVERY[sample["delivery"][j]]
    key = ask(memory, scope, start * HOUR, "previous_week_returns", delivery=status)
    if not key:
        raise ValueError("预算或证据不满足询问条件")
    record = dict(at=start, delivery=status, response=None, confirmed72=None)
    lag = sample["lag"][j]
    release = start + lag
    if lag >= 0 and release <= now and release < min(withdrawn, changed):
        fault = sample["fault"][j]
        code = sample["reply"][j]
        if fault:
            state = "other_member" if fault == 1 else "other_object"
        elif code in (5, 6):
            state = REPLIES[code]
        else:
            answer(memory, scope, release * HOUR, key, REPLIES[code], explicit=True)
            state = "saved"
        record["response"] = dict(at=release, status=state)
    end = start + WINDOW
    if now >= end:
        record["confirmed72"] = bool(
            end < min(withdrawn, changed) and lookup(memory, scope, end * HOUR)
        )
    return record


def review(memory, scope, sample, blocked):
    key = FOLLOW_GATES[sample["unsafe"]]
    if blocked or key == "unknown":
        return dict(
            condition=blocked or key,
            advice="quiet",
            reason="当前范围不再适用，未生成建议。",
            survey=None,
        )
    state = dict(
        heating=key != "off",
        playing=True,
        occupied=key == "occupied",
        water=key == "water",
        drying=False,
        bath_end=FOLLOW * HOUR - 600,
    )
    result = advise(memory, scope, FOLLOW * HOUR, state, exception=key in ("paused", "exception"))
    return dict(
        condition=key,
        advice=result.choice,
        reason=result.why,
        survey=[None if value < 0 else bool(value) for value in sample["survey"]],
    )


def simulate(model, sample, item, arm, now, blocks, stop):
    bounds = boundary(sample, blocks, stop)
    withdrawn, changed, declined = bounds
    rows, j = schedule(model, sample, arm, blocks, now, bounds)
    memory = empty_memory()
    scope = Scope(f"example-{item}", sample["member"])
    question = None
    if j is not None:
        question = contact(sample, scope, memory, j, now, withdrawn, changed)
    blocked = None
    if withdrawn <= now:
        revoke(memory, scope, withdrawn * HOUR)
        blocked = "revoked"
    elif changed <= now:
        blocked = "binding"
    elif declined <= now:
        blocked = "no_consent"
    hidden = False
    for row in rows:
        if row["gate"] in ("open", "unknown"):
            hidden = row["gate"] == "unknown"
    if now == FOLLOW:
        hidden = FOLLOW_GATES[sample["unsafe"]] == "unknown"
    if hidden or blocked:
        # Earlier forecasts also encode a participant's history. An unidentified
        # viewer must not receive them, even when the template hides the results.
        for row in rows:
            row["values"] = None
            row["choice"] = dict(take=False, why="hidden" if hidden else blocked)
    pref = None if blocked or hidden else lookup(memory, scope, now * HOUR)
    if pref is not None:
        pref = dict(
            at=pref["at"] // HOUR,
            value=pref["value"],
            goal=pref["goal"],
            remind=pref["remind"],
            minutes=pref["minutes"],
        )
    return dict(
        arm=arm,
        openings=rows,
        used=None if hidden else j is not None,
        question=None if hidden else question,
        hidden=hidden,
        blocked=blocked,
        memory=pref,
        follow=review(memory, scope, sample, blocked) if now == FOLLOW else None,
    )


def play(data):
    if set(data) != {"item", "arm", "peer", "hour", "blocks", "stop"}:
        raise ValueError("询问回放参数不完整")
    item = data["item"]
    now = data["hour"]
    stop = data["stop"]
    if type(item) is not int or type(now) is not int or not 0 <= now <= FOLLOW:
        raise ValueError("片段或时间无效")
    if stop is not None and (type(stop) is not int or not 0 <= stop <= FOLLOW):
        raise ValueError("撤销时刻无效")
    blocks = data["blocks"]
    if type(blocks) is not list or len(blocks) != len(SLOTS) or any(b not in GATES for b in blocks):
        raise ValueError("现场条件无效")
    arms = data["arm"], data["peer"]
    if any(a not in ARMS for a in arms):
        raise ValueError("询问策略不存在")
    bundle = archive("examples")
    if not 1 <= item <= len(bundle["cases"]):
        raise ValueError("片段不存在")
    sample = bundle["cases"][item - 1]
    paths = [simulate(bundle["model"], sample, item, arm, now, blocks, stop) for arm in arms]
    return dict(
        item=item,
        hour=now,
        member=None if paths[0]["hidden"] else sample["member"],
        paths=paths,
        mode="synthetic",
        # Echo only the active prefix. Two views may share a cursor but
        # differ in consent, identity or replacement history.
        applied=dict(
            blocks=blocks[: sum(t <= now for t in SLOTS)],
            stop=stop if stop is not None and stop <= now else None,
        ),
        model_seed=bundle["seed"],
    )
