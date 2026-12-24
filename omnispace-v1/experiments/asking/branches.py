"""Join outcomes only after choosing a contact. Reuse the product's scoped, revocable memory."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from omni.ask_runtime import FOLLOW, FOLLOW_GATES, REPLIES, SLOTS, WEEK_END, WINDOW
from omni.memory import Scope, advise, answer, ask, empty_memory, lookup, revoke

from .population import Answers, Arrays, Panel

HOUR = 3600
DELIVERY = ("failed", "delivered", "read")
STATES = (
    "failed",
    "silent",
    "unread",
    "wrong_person",
    "other_object",
    "revoked",
    "exception",
    "unconfirmed",
    "confirmed",
)
CONDITIONS = dict(
    heating=True, playing=True, water=False, occupied=False, drying=False, bath_end=FOLLOW * HOUR - 600
)


@dataclass(frozen=True)
class Branches(Arrays):
    reason: np.ndarray  # disposition of this attempt after a uniform 72 hours
    short: np.ndarray  # reusable choice code at +72 h
    week: np.ndarray  # what an assessment at the end of the same week could see
    later: np.ndarray  # applicable preference at the common follow-up occasion
    shadow: np.ndarray


def applicable(memory, scope, when, changed):
    visible = scope if changed > when else replace(scope, version=scope.version + 1)
    pref = lookup(memory, visible, when * HOUR)
    return REPLIES.index(pref["value"]) if pref else 0


def branch(panel: Panel, observations: Answers, i: int, j: int):
    """One scoped copy. Never query the reply of another slot or update another arm."""
    if not 0 <= j < len(SLOTS) or not 0 <= i < len(panel.home) or panel.gate[i, j]:
        raise ValueError("不能在关闭的机会中询问")
    delivery = int(observations.delivery[i, j])
    if not 0 <= delivery < len(DELIVERY):
        raise ValueError("没有这次随机询问的记录")
    memory = empty_memory()
    scope = Scope(str(panel.home[i]), str(panel.member[i]))
    slot = SLOTS[j]
    question = ask(memory, scope, slot * HOUR, "previous_week_returns", delivery=DELIVERY[delivery])
    if question is None:
        raise RuntimeError("未通过真实询问预算检查")
    lag = int(observations.lag[i, j])
    withdrawn = int(observations.revoke[i])
    changed = int(observations.replace[i])
    fault = int(observations.fault[i, j])
    code = int(observations.reply[i, j])
    reply = slot + lag
    if min(withdrawn, changed) <= slot:
        raise ValueError("在失效范围内询问")
    if withdrawn <= reply:
        revoke(memory, scope, withdrawn * HOUR)
    unanswered = ("failed", "unread", "silent")[delivery]
    mismatch = None
    if fault == 1:
        mismatch = "wrong_person"
    elif fault == 2 or changed <= reply:
        mismatch = "other_object"
    elif withdrawn <= reply:
        mismatch = "revoked"
    if lag < 0 or lag > FOLLOW - slot:
        reason = unanswered
    elif code in (5, 6):
        reason = mismatch or REPLIES[code]
    elif delivery and 1 <= code <= 4:
        respondent = replace(
            scope,
            member="different" if fault == 1 else scope.member,
            version=2 if fault == 2 or changed <= reply else 1,
        )
        try:
            answer(memory, respondent, reply * HOUR, question, REPLIES[code], explicit=True)
        except ValueError:
            if not mismatch:
                raise
            reason = mismatch
        else:
            assert mismatch is None
            reason = "confirmed"
    else:
        raise ValueError("送达和答复记录不一致")
    if reply < withdrawn <= FOLLOW:
        revoke(memory, scope, withdrawn * HOUR)
    cutoff = slot + WINDOW
    short = applicable(memory, scope, cutoff, changed)
    week = applicable(memory, scope, WEEK_END, changed)
    gate = FOLLOW_GATES[int(observations.unsafe[i])]
    actual = replace(
        scope,
        member="unknown" if gate == "unknown" else scope.member,
        version=2 if changed <= FOLLOW else 1,
    )
    later = applicable(memory, actual, FOLLOW, FOLLOW + 1)
    state = CONDITIONS | {
        "water": gate == "water",
        "occupied": gate == "occupied",
        "heating": gate != "off",
    }
    result = advise(memory, actual, FOLLOW * HOUR, state, exception=gate in ("exception", "paused"))
    shadow = result.choice == "suggest"
    if lag > WINDOW:
        # A later reply and permanent silence look identical at this cutoff.
        reason = unanswered
    elif reason == "confirmed" and not short:
        reason = "revoked" if withdrawn <= cutoff else "other_object"
    assert short == 0 or short == code
    assert bool(short) == (reason == "confirmed")
    assert shadow == (later == REPLIES.index("remind10") and gate == "open")
    return STATES.index(reason), short, week, later, int(shadow)


def derive(panel, observations):
    shape = panel.gate.shape
    valid = observations.delivery >= 0
    out = np.full((*shape, 5), -1, dtype=np.int8)
    for i, j in zip(*np.where(valid), strict=True):
        out[i, j] = branch(panel, observations, i, j)
    return Branches(*np.moveaxis(out, -1, 0))
