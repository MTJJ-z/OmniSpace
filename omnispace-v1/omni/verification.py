"""Score only frozen predictions on the part of the synthetic path already observed."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from statistics import fmean

from . import week
from .series import FUTURE, REGRESSION, TYPICAL

POINTS = {
    "typical": (0, "heating"),
    "on10s": (10, "heating"),
    "bath5m": (300, "occupied"),
    "play5m": (300, "playing"),
    "on2h": (week.SPAN, "heating"),
}
TARGETS = TYPICAL + FUTURE
BREAKS = {
    "remind": "intervention",
    "ask": "intervention",
    "edit": "fork",
    "replace": "binding",
    "untimed": "untimed",
}


@dataclass(frozen=True)
class Outcome:
    status: str
    time: int | None = None
    value: bool | float | None = None
    source: str | None = None


def verified(value, when, source):
    return Outcome("verified", when, value, source)


def _visible(s, row):
    day, offset = row["day"], row["offset"]
    return (
        row["member"] == s["member"]
        and row["version"] == s["version"]
        and row["at"] == week.start(day) + offset
        and (day, offset) <= (s["day"], s["now"])
    )


def _breaks(s, day, cut, events):
    stops = [(e["time"], e["kind"]) for e in events if e["kind"] in BREAKS]
    stops.extend(
        (choice["offset"], "ask")
        for choice in s["choices"]
        if choice["day"] == day
        and choice["offset"] <= cut
        and choice["member"] == s["member"]
        and choice["version"] == s["version"]
        and choice["action"] == "ask"
    )
    if not stops:
        return None
    at, kind = min(stops)
    return Outcome(BREAKS[kind], at, source=kind)


def _heating(day, when, snap):
    heat = snap(day, when).fact(*week.FACTS["heating"])
    return heat.value if heat.valid else None


def _point(day, at, key, snap):
    state = snap(day, at)
    fact = state.fact(*week.FACTS[key])
    if not fact.valid or type(fact.value) is not bool:
        return Outcome("invalid", at, source=fact.validity)
    if key == "occupied":
        water = state.fact(*week.FACTS["water"])
        if not water.valid or water.value and not fact.value:
            return Outcome("invalid", at, source="water")
    return verified(fact.value, at, key)


def _integrate(day, anchor, end, events, snap):
    """Only complete simulated transition logs can supply elapsed time and reopening."""
    heat = _heating(day, anchor, snap)
    if heat is None:
        return (Outcome("invalid", anchor),) * 2
    last = anchor
    used = 0
    reopened = False
    for e in events:
        t, kind = e["time"], e["kind"]
        if not anchor < t <= end or kind not in week.MODE_CHANGES:
            continue
        if heat:
            used += t - last
        changed = _heating(day, t, snap)
        if changed is not week.MODE_CHANGES[kind] or changed is heat:
            return (Outcome("invalid", t),) * 2
        reopened |= changed
        last, heat = t, changed
    if heat is not _heating(day, end, snap):
        return (Outcome("invalid", end),) * 2
    if heat:
        used += end - last
    return verified(reopened, end, "cycle"), verified(used / 60, end, "cycle")


def _manual(s, day, anchor, cut, stop, events, snap):
    if s["member"] != "U":
        return (Outcome("actor"),) * 2
    for e in events:
        t, kind = e["time"], e["kind"]
        if t <= anchor or (stop and t >= stop.time) or kind not in ("self", "timer"):
            continue
        if _heating(day, t, snap) is not False:
            return (Outcome("invalid", t),) * 2
        # The target is the first stop of this heating interval. A timer
        # competes with a manual stop but supplies no personal duration.
        if kind == "timer":
            return verified(False, t, kind), Outcome("timer", t)
        dt = t - anchor
        return verified(dt <= 1800, t, kind), verified(dt / 60, t, kind)
    if stop:
        return (stop,) * 2
    if cut == week.SPAN:
        return (Outcome("unconfirmed", cut),) * 2
    # Passing 30 minutes alone cannot label a personal negative. Wait for
    # a timed and attributable stop or close this window without a label.
    short = (
        Outcome("pending", min(anchor + 1800, week.SPAN))
        if cut < anchor + 1800
        else Outcome("await_actor", week.SPAN)
    )
    return short, Outcome("pending", week.SPAN)


def _outcomes(s, day, anchor, snap):
    cut = week.at_day(s, day)
    events = week.trace(s, day, cut)
    stop = _breaks(s, day, cut, events)

    def unavailable(due):
        if stop and stop.time <= due:
            return stop
        if due > week.SPAN:
            return Outcome("short")
        if cut < due:
            return Outcome("pending", due)
        return None

    results = {}
    for key, (seconds, sensor) in POINTS.items():
        t = anchor + seconds
        blocked = unavailable(t) if seconds else None
        results[key] = blocked or _point(day, t, sensor, snap)
    blocked = unavailable(anchor + week.SPAN)
    results["reopen2h"], results["duration2h"] = (
        (blocked, blocked) if blocked else _integrate(day, anchor, anchor + week.SPAN, events, snap)
    )
    results["self30m"], results["self_minutes"] = _manual(s, day, anchor, cut, stop, events, snap)
    return results


def _score(key, prediction, outcome):
    if prediction is None:
        return {"status": "no_prediction"}
    unit = "minutes" if key in REGRESSION else "brier"
    estimate = prediction * 120 if key in REGRESSION else prediction
    result = dict(
        status=outcome.status, offset=outcome.time, source=outcome.source, estimate=estimate, unit=unit
    )
    if outcome.status == "verified":
        error = estimate - float(outcome.value)
        result.update(actual=outcome.value, error=abs(error) if key in REGRESSION else error**2)
    return result


def _report(s, stamp, truth):
    day, anchor = stamp["day"], stamp["offset"]
    if "_path" not in stamp:
        values = dict.fromkeys(TARGETS, Outcome("legacy"))
    elif stamp["version"] != week.version_at(s, day, anchor) or stamp["_path"] != week.witness(
        s, day, anchor
    ):
        values = dict.fromkeys(TARGETS, Outcome("changed"))
    else:
        values = truth(day, anchor)
    f = stamp["forecast"]
    predictions = {"typical": f["typical"], **f["future"].get("quiet", {})}
    return {key: _score(key, predictions.get(key), values[key]) for key in TARGETS}


def review(s):
    """The cache lasts one render, shared only by candidates from this observation cut."""

    @lru_cache(None)
    def snap(day, offset):
        if day > s["day"] or offset > week.at_day(s, day):
            raise ValueError("核对时间越过当前回放")
        return week.snapshot(s, day, offset)

    @lru_cache(None)
    def truth(day, offset):
        return _outcomes(s, day, offset, snap)

    rows = []
    for stamp in sorted(s["cuts"], key=lambda v: v["at"]):
        if _visible(s, stamp):
            public = {k: v for k, v in stamp.items() if k != "_path"}
            rows.append(deepcopy(public) | {"checks": _report(s, stamp, truth)})
    return rows


def aggregate(rows):
    """Don't inflate sample sizes by saving the same event with a different advice or intent head."""
    grouped = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        identity = (row["forecast"]["model"], row["mask"], tuple(sorted(set(row["edges"]))))
        for name, item in row["checks"].items():
            if item["status"] == "verified":
                grouped[identity][name].setdefault(row["at"], item["error"])
    return [
        {
            "model": model,
            "mask": mask,
            "edges": list(edges),
            "metrics": {
                task: dict(n=len(errors), mean=fmean(errors.values()))
                for task, errors in targets.items()
            },
        }
        for (model, mask, edges), targets in grouped.items()
    ]


def panel(s):
    """Presentation keeps the original bookmarks separate from changing verification results."""
    rows = review(s)
    scores = aggregate(rows)
    checks = [row.pop("checks") for row in rows]
    return {"saved": rows, "checks": checks, "scores": scores}
