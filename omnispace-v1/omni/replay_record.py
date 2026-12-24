"""A scoped review of the selected synthetic replay, never a session backup."""

from __future__ import annotations

from copy import deepcopy

from . import verification, watching, week

CLOCK = ("day", "offset", "at", "member", "version")
PREFERENCE = ("at", "expires", "value", "goal", "remind", "minutes", "max_count", "origin")


def fields(row, names):
    return {k: deepcopy(row[k]) for k in names if k in row}


def _personal(s):
    active = watching.preference_view(s)
    # The edit lock refers to later answers. A historical read has no use
    # for the lock, internal sequence numbers or the unredacted answer ledger.
    public = fields(active, ("budget", "budget_from", "remaining"))
    pref = active["preference"]
    public["preference"] = fields(pref, PREFERENCE) if pref else None
    public["questions"] = []
    replies = {a["question"]: a for a in active["actions"] if a["action"] == "answer"}
    for item in active["questions"]:
        row = fields(item, ("id", "at", "delivery", "answered", "open"))
        reply = replies.get(row["id"])
        if row["answered"] and reply and reply["at"] >= row["at"]:
            row["reply"] = {
                "at": reply["at"],
                "delay_seconds": reply["at"] - row["at"],
                "confirmed": reply["confirmed"],
            }
        public["questions"].append(row)
    public["actions"] = [
        fields(a, (*CLOCK, "action", "question", "confirmed")) for a in active["actions"]
    ]
    return public


def _visible(s, day, offset, version):
    return (
        type(version) is int
        and version == s["version"]
        and (day, offset) <= (s["day"], s["now"])
        and week.version_at(s, day, offset) == version
    )


def _edits(s, known):
    result = []
    for event in s["edits"]:
        if not _visible(s, event["day"], event["time"], event.get("version")):
            continue
        personal = "member" in event
        if personal and (not known or event["member"] != s["member"]):
            continue
        keys = ("exception",) if personal else (*watching.SENSORS, "paused", "shared", "end_age")
        edit = fields(event["change"], keys)
        if edit:
            result.append(fields(event, ("day", "time", "version", "member")) | {"change": edit})
    return sorted(result, key=lambda row: (row["day"], row["time"]))


def _requests(s):
    return [
        fields(r, CLOCK)
        for r in s["requests"]
        if r["member"] == s["member"]
        and _visible(s, r["day"], r["offset"], r["version"])
        and r["at"] == week.start(r["day"]) + r["offset"]
    ]


def _predictions(s):
    # Verification attaches actual outcomes only when visible. Keep them
    # parallel to, never embedded inside, the original estimation inputs.
    cuts, checks = [], []
    for row in verification.review(s):
        if not _visible(s, row["day"], row["offset"], row["version"]):
            continue
        saved = fields(row, (*CLOCK, "action", "head", "mask", "edges", "evidence"))
        saved["forecast"] = fields(
            row["forecast"], ("available", "model", "seed", "typical", "future", "gates", "intent")
        )
        saved["advice"] = fields(row["advice"], ("choice", "due", "why"))
        cuts.append(saved)
        checks.append(row["checks"])
    return cuts, checks


def project(s):
    """Rebuild at the committed member, time and binding. Accept no client selectors."""
    scope = watching.scope(s)
    known = scope.known
    flags, facts, seen = watching.observed(s, s["now"])
    live = watching.compare_paths(s, flags, seen)
    advice, records = watching.shadow(s, week.diary(s)["self"])
    cuts, checks = _predictions(s) if known else ([], [])
    return {
        **watching.cursor(s),
        "origin": week.HOME,
        "target": scope.target,
        "context": scope.context,
        "scope": "member" if known else "shared_observations",
        "observed": seen,
        "facts": facts,
        "actual": week.summary(s, s["day"], s["now"])["action"],
        "control": fields(live, ("allowed", "risk", "blocked", "sent", "commands")),
        "advice": advice if known else None,
        "recommendations": records if known else [],
        "memory": _personal(s) if known else None,
        "requests": _requests(s) if known else [],
        "edits": _edits(s, known),
        "replacements": [
            fields(r, ("day", "time", "at", "version"))
            for r in s.get("replacements", [])
            if _visible(s, r["day"], r["time"], r["version"])
            and r["at"] == week.start(r["day"]) + r["time"]
        ],
        "cuts": cuts,
        "checks": checks,
    }
