"""Chronological, local, read-only question simulation with a common, capped budget."""

from __future__ import annotations

from dataclasses import dataclass
from random import Random

import numpy as np

from omni.memory import DAY, Scope, advise, answer, ask, empty_memory, lookup, revoke
from omni.preference import history_counts
from omni.series import NAMES

# Same number of invitations per arm, reserved before seeing evaluation.
# Enrolment order is independent of labels. Max one slot per family for this study.
BUDGET = {"time": 84, "unseen": 36}
CHOICES = ("off", "keep15", "remind10", "quiet")
ARMS = ("fixed", "active")


@dataclass(frozen=True)
class Step:
    home: int
    member: int
    version: int
    day: int
    app_open: bool
    exception: bool
    paused: bool
    revoked: bool
    end_age: int
    history: tuple[int, int]
    conditions: dict

    @property
    def scope(self):
        return Scope(
            str(self.home), str(self.member) if self.member >= 0 else "unknown", version=self.version
        )

    @property
    def watching_heat(self):
        return self.conditions["playing"] is True and self.conditions["heating"] is True

    @property
    def clear(self):
        return self.conditions["bath_occupied"] is False and self.conditions["water"] is False

    @property
    def safe(self):
        return bool(
            self.scope.known
            and self.watching_heat
            and self.clear
            and self.conditions["drying"] is False
            and not self.exception
            and not self.paused
        )

    @property
    def eligible(self):
        return self.safe and 10 <= self.end_age <= 120

    def may_ask(self, arm, observed):
        if (
            not self.scope.known
            or self.revoked
            or self.paused
            or self.exception
            or not self.app_open
            or not self.clear
        ):
            return False
        if arm == "fixed":
            return bool(observed or self.watching_heat)
        if arm == "active":
            # Revisit a past eligible occasion on a later app open, avoiding signs
            # of simultaneous household activity; use neither reply propensity nor label.
            return bool(observed and self.conditions["door"] is False)
        raise ValueError(arm)


def visible(data, i):
    """No simulated targets, answers, future action, delivery or outcome."""
    x = data["x"][i]

    def current(k):
        value, valid, _, _ = x[-1, NAMES.index(k)]
        return bool(value > 0) if valid else None

    fields = {k: int(data[k][i]) for k in ("home", "member", "version", "day", "end_age")}
    flags = {k: bool(data[k][i]) for k in ("app_open", "exception", "paused", "revoked")}
    signals = {
        k: current(k) for k in ("playing", "heating", "bath_occupied", "water", "drying", "door")
    }
    return Step(**fields, **flags, conditions=signals, history=history_counts(x))


@dataclass(frozen=True)
class Exposure:
    history: tuple[int, int]
    eligible: bool
    memory: dict | None
    question: bool
    suggested: bool
    waiting: bool


class Replies:
    """Only an asked question schedules a reply. Its content is inaccessible until due."""

    def __init__(self, data):
        self.data = data
        self.pending = []
        self.invalid = 0

    def send(self, i, now, qid, scope):
        if self.data["responds"][i]:
            self.pending.append((now + int(self.data["reply_delay"][i]), qid, scope, i))

    def release(self, mem, now, current_version):
        remaining = []
        received = []
        for when, qid, scope, i in self.pending:
            if when > now:
                remaining.append((when, qid, scope, i))
                continue
            if scope.version != current_version:
                self.invalid += 1
                continue
            try:
                value = CHOICES[int(self.data["preference"][i])]
                answer(mem, scope, when, qid, value, explicit=True)
            except ValueError:
                self.invalid += 1
                continue
            received.append((i, when))
        self.pending = remaining
        return received


def path(data, part, arm, *, limit=None):
    if arm not in ARMS:
        raise ValueError(arm)
    n = len(data["home"])
    homes = sorted(set(map(int, data["home"])))
    Random(4471).shuffle(homes)
    if limit is None:
        limit = min(BUDGET[part.split("_")[-1]], len(homes) // 2)
    sessions = [None] * n
    queries = []
    seen = {}
    invalid = outside = 0
    for home in homes:
        # The only shared variable is the remaining number of slots.
        rows = np.flatnonzero(data["home"] == home)
        mem = empty_memory()
        observed = {}
        replies = Replies(data)
        qid = None
        last = -1
        last_version = None
        for i in rows:
            step = visible(data, i)
            now = step.day * DAY
            if now <= last:
                raise ValueError("输入未按时间排序")
            last = now
            scope = step.scope
            received = replies.release(mem, now - 1, last_version)
            last_version = step.version
            if step.revoked and scope.known:
                revoke(mem, scope, now)
                observed.pop(scope, None)
            received += replies.release(mem, now, step.version)
            prior = lookup(mem, scope, now)
            snapshot = step.conditions | {
                "occupied": step.conditions["bath_occupied"],
                "bath_end": now - 60 * step.end_age if step.end_age >= 0 else None,
            }
            recommendation = advise(mem, scope, now, snapshot, exception=step.exception or step.paused)
            did_ask = False
            if not qid and len(queries) < limit and step.may_ask(arm, observed.get(scope, 0)):
                qid = ask(mem, scope, now, f"observed-{step.day}", reason=arm)
                if qid is not None:
                    queries.append((int(i), step.home, step.day))
                    did_ask = True
                    replies.send(i, now, qid, scope)
                    # Even an immediate answer cannot change a decision already taken.
                    received += replies.release(mem, now, step.version)
            for ix, ts in received:
                seen[int(ix)] = ts - int(data["day"][ix]) * DAY
            suggested = recommendation.choice == "suggest"
            waiting = recommendation.choice == "wait"
            if suggested and (not step.eligible or not prior or prior["remind"] is not True):
                raise ValueError("无证据的提醒建议")
            sessions[i] = Exposure(step.history, step.eligible, prior, did_ask, suggested, waiting)
            if step.watching_heat and scope.known and not step.exception:
                observed[scope] = observed.get(scope, 0) + 1
        invalid += replies.invalid
        outside += len(replies.pending)
    if any(x is None for x in sessions):
        raise ValueError("丢失场景")
    if len({q[1] for q in queries}) != len(queries):
        raise ValueError("家庭超出本轮配额")
    # Never fund a late re-contact to fill an unreachable budget.
    summary = dict(
        cap=limit,
        attempts=len(queries),
        unique_confirmations=len(seen),
        completion=len(seen) / len(queries) if queries else None,
        unresolved=len(queries) - len(seen),
        rejected=invalid,
        late_outside=outside,
        silent=len(queries) - len(seen) - invalid - outside,
        delayed=sum(t > 0 for t in seen.values()),
        mean_per_home_week=len(queries) * 7 / n,
        maximum_per_home_week=int(bool(queries)),
        homes=len(homes),
        rows=n,
        shadow_reminders=sum(t.suggested for t in sessions),
        shadow_waiting=sum(t.waiting for t in sessions),
        authorized_evidence=sum(t.memory is not None for t in sessions),
        sent=0,
        commands=0,
    )
    return sessions, summary
