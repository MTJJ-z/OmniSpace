"""Scoped explicit preferences. No network, household identity lookup or device control."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from typing import Literal

DAY = 86400
WEEK = 7 * DAY
REPLY_WINDOW = 14 * DAY
PREFERENCES = {
    # The desired outcome, reminder consent and delay are independent.
    "remind10": ("off_after_bath", True, 10),
    "off": ("off_after_bath", None, None),
    "keep15": ("keep_15m", None, None),
    "quiet": (None, False, None),
}
STATUS = {"not_sent", "failed", "delivered", "read"}


@dataclass(frozen=True)
class Scope:
    home: str
    member: str
    target: str = "ha/bath-heater"
    version: int = 1
    context: str = "watching_after_bath"

    @property
    def known(self):
        return bool(
            self.home
            and self.member not in ("", "unknown", None)
            and self.target
            and self.version > 0
            and self.context
        )


def empty_memory():
    return {"seq": 0, "questions": [], "preferences": [], "revocations": []}


def _same_person(item, scope):
    return (item["scope"]["home"], item["scope"]["member"]) == (scope.home, scope.member)


def _matching(items, scope, now):
    return [r for r in items if r["scope"] == asdict(scope) and r["at"] <= now]


def lookup(memory, scope, now):
    if not scope.known:
        return None
    rows = _matching(memory["preferences"], scope, now)
    revoked = max((r["at"] for r in _matching(memory["revocations"], scope, now)), default=-1)
    # A revision that is effective now ends all earlier choices, even after it expires.
    latest = max(rows, key=lambda x: (x["at"], x["seq"]), default=None)
    return deepcopy(latest) if latest and latest["at"] > revoked and now < latest["expires"] else None


def ask(memory, scope, now, evidence, *, delivery="read", budget=1, window=WEEK, reason="repeat"):
    """Simulate one question. Never contact anyone. The quota counts all attempts."""
    if not scope.known or not evidence:
        return None
    if delivery not in STATUS or type(budget) is not int or not 0 <= budget <= 3 or window < DAY:
        raise ValueError("询问参数无效")
    prior = [q for q in memory["questions"] if _same_person(q, scope) and now - window < q["at"] <= now]
    if len(prior) >= budget or any(q["at"] > now - DAY for q in prior):
        return None
    if lookup(memory, scope, now) and reason != "change":
        return None
    same = _matching(memory["questions"], scope, now)
    if any(q["evidence"] == evidence for q in same):
        return None
    if any(q["expires"] > now and q["answer_at"] is None for q in same):
        return None
    memory["seq"] += 1
    q = dict(
        id="Q" + str(memory["seq"]),
        scope=asdict(scope),
        at=now,
        delivery=delivery,
        expires=now + REPLY_WINDOW,
        evidence=evidence,
        answer_at=None,
        reason=reason,
    )
    memory["questions"].append(q)
    return q["id"]


def save(memory, scope, now, value, *, explicit, origin="settings", lifetime=90 * DAY):
    if (
        not scope.known
        or explicit is not True
        or value not in PREFERENCES
        or not 0 < lifetime <= 365 * DAY
    ):
        raise ValueError("只有本人在明确范围内确认后才能保存偏好")
    if any(r["at"] >= now for r in _matching(memory["revocations"], scope, now)):
        raise ValueError("同一时刻的撤销优先")
    goal, allowed, minutes = PREFERENCES[value]
    memory["seq"] += 1
    row = dict(
        scope=asdict(scope),
        at=now,
        expires=now + lifetime,
        seq=memory["seq"],
        value=value,
        goal=goal,
        remind=allowed,
        minutes=minutes,
        max_count=1 if allowed else 0,
        origin=origin,
    )
    memory["preferences"].append(row)
    return row["seq"]


def answer(memory, scope, now, question, value, *, explicit=False):
    """A disclosed reply only affects this scope and times from the reply onward."""
    if value not in PREFERENCES or not scope.known:
        raise ValueError("回答不明确")
    q = next((r for r in _matching(memory["questions"], scope, now) if r["id"] == question), None)
    if (
        not q
        or q["answer_at"] is not None
        or q["expires"] <= now
        or q["delivery"] not in ("delivered", "read")
    ):
        raise ValueError("原问题已经失效、未送达或与当前对象不匹配")
    changed = _matching(memory["preferences"] + memory["revocations"], scope, now)
    if any(r["at"] >= q["at"] for r in changed):
        raise ValueError("期间偏好已改变，需重新确认")
    if explicit is True:
        save(memory, scope, now, value, explicit=True, origin=question)
    q["answer_at"] = now
    # Unconfirmed content is never added to retrievable memory.
    return dict(question=question, at=now, confirmed=explicit is True, goal=PREFERENCES[value][0])


def revoke(memory, scope, now):
    if not scope.known:
        raise ValueError("身份未核实")
    memory["revocations"].append({"at": now, "scope": asdict(scope)})
    for q in _matching(memory["questions"], scope, now):
        q["expires"] = min(now, q["expires"])


def clear_person(memory, home, member):
    for k in ("questions", "preferences", "revocations"):
        memory[k] = [r for r in memory[k] if not _same_person(r, Scope(home, member))]


def public_memory(memory, scope, now):
    """No later answer time or revoked content should be visible at replay time."""
    rows = []
    for q in _matching(memory["questions"], scope, now):
        answered = q["answer_at"] is not None and q["answer_at"] <= now
        rows.append(
            {
                "id": q["id"],
                "at": q["at"],
                "delivery": q["delivery"],
                "answered": answered,
                "open": not answered and now < q["expires"] and q["delivery"] in ("read", "delivered"),
            }
        )
    return {"preference": lookup(memory, scope, now), "questions": rows}


@dataclass(frozen=True)
class Advice:
    choice: Literal["quiet", "wait", "suggest", "clarify"]
    why: str
    due: int | None = None


def advise(
    memory, scope, now, observed, *, exception=False, previous=False, repeat=0, app_open=False, budget=1
):
    """A shadow recommendation has no route to an actuator or notification service."""
    if previous or exception:
        return Advice("quiet", "已合并本次判断，或家人要求这次不打扰")
    if not scope.known:
        return Advice("quiet", "无法核实成员，不能套用个人偏好")
    pref = lookup(memory, scope, now)
    if pref and pref["remind"] is False:
        return Advice("quiet", "本人已保存观影时不提醒")
    if not pref and app_open and repeat >= 2:
        # Try against an isolated copy. A hypothetical question spends no budget.
        trial = deepcopy(memory)
        if ask(trial, scope, now, "return-" + str(repeat), budget=budget):
            return Advice("clarify", "多次折返不等于遗忘，打开应用时可询问期望")
    if observed.get("heating") is not True or observed.get("playing") is not True:
        return Advice("quiet", "未确认正在观影且取暖仍开")
    if any(observed.get(k) is not False for k in ("water", "occupied", "drying")):
        return Advice("quiet", "无法排除有人、用水或延时干燥")
    if not pref or pref["remind"] is not True:
        return Advice("quiet", "尚无适用的提醒偏好，保留遗漏和有意保温两种解释")
    end = observed.get("bath_end")
    if type(end) is not int or not 0 <= now - end <= 7200:
        return Advice("quiet", "缺少可信的本次洗浴结束时间，不能用开播时间代替")
    due = end + pref["minutes"] * 60
    if pref["at"] > due:
        return Advice("quiet", "答复迟于原提醒时机，不补发")
    if now < due:
        return Advice("wait", "从洗浴结束开始计时，到点复查", due)
    return Advice("suggest", "已核实本人偏好、时间与浴室状态，仅记录一次影子建议", due)
