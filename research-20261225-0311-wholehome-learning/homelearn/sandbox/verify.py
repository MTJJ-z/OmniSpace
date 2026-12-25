"""Independent outcome accounting. Hidden choices are scoring inputs only."""

import math
from collections import Counter, defaultdict

from homelearn.contracts import Mode
from homelearn.service.types import Choice, Signal


def check(condition, message):
    if not condition:
        raise ValueError(message)


def matches(mode, target, wish):
    return mode == wish.mode and (not wish.on or abs(target - wish.target) <= 1)


def fires(rule, temp):
    return temp >= rule["trigger"] if rule["mode"] == Mode.COOL else temp <= rule["trigger"]


def validate(days, journal, gate, temperatures):
    trials = {}
    supports = defaultdict(dict)
    offers = {}
    choices = Counter()
    active = None
    prior = None
    approved = 0
    prior_stop = -1
    blocked = {}
    by_day = defaultdict(list)
    for record in journal:
        by_day[record["day"]].append(record)
    for i, day in enumerate(days):
        check(day["day"] == i and day["version"] == active, "unapproved version")
        automatic = day["action"] != Mode.OFF
        observable = day["origin"] in (Signal.MANUAL, Signal.QUIET)
        check(not (automatic and observable), "automated action labeled as natural evidence")
        check(
            automatic == bool(active and day["eligible"] and fires(prior, temperatures[i])),
            "unexpected action",
        )
        if automatic:
            check(
                (day["action"], day["target"]) == (prior["mode"], prior["target"]), "out of policy scope"
            )
        if day["trial"]:
            draft = trials[day["trial"]]
            check(draft["trained_through"] < i, "trial saw its evaluation label")
            rule = draft["rule"]
            expected = day["eligible"] and fires(rule, temperatures[i])
            check(expected == (day["candidate"] != Mode.OFF), "wrong hypothetical trigger")
        for event in by_day[i]:
            t = event["trial"]
            if event["kind"] == "candidate":
                draft = event["draft"]
                check(draft["trained_through"] == i and t not in trials, "stale candidate")
                origins = draft["origin_days"]
                check(
                    len(origins) == len(set(origins)) and all(prior_stop < d <= i for d in origins),
                    "invalid training day",
                )
                check(
                    all(
                        days[d]["origin"] in (Signal.MANUAL, Signal.QUIET, Signal.ADJUST)
                        for d in origins
                    ),
                    "hidden label used",
                )
                known = sum(days[d]["origin"] in (Signal.MANUAL, Signal.QUIET) for d in origins)
                same = sum(days[d]["known_mode"] == draft["rule"]["mode"] for d in origins)
                check(
                    known >= gate.min_days and same >= gate.min_specific_days,
                    "insufficient effective days",
                )
                trials[t] = draft
            elif event["kind"] == "evidence":
                item = event["item"]
                check(
                    item["day"] == i and day["trial"] == t and i not in supports[t],
                    "invalid evidence date",
                )
                check(
                    item["source"] == day["origin"]
                    and day["origin"] in (Signal.MANUAL, Signal.QUIET, Signal.ADJUST),
                    "invalid evidence source",
                )
                check(
                    item["observed"]["mode"] == day["known_mode"]
                    and item["observed"]["target"] == day["known_target"],
                    "unknown answer used",
                )
                if item["supports"] is not None:
                    match = day["candidate"] == day["known_mode"] and (
                        abs(day["candidate_target"] - day["known_target"]) <= gate.accuracy_tolerance
                    )
                    check(match == item["supports"], "incorrect prediction score")
                supports[t][i] = item
            elif event["kind"] == "offer":
                check(
                    i not in offers and day["offer"] and day["trial"] == t,
                    "duplicate or unscheduled offer",
                )
                offer = event["offer"]
                draft = trials[t]
                check(offer["replaces"] == active and offer["rule"] == draft["rule"], "offer mismatch")
                token = tuple(offer["rule"][k] for k in ("mode", "trigger", "target"))
                check(blocked.get(token, -1) <= i, "repeated rejected proposal")
                weights = [
                    (item["weight"] * 2 ** ((d - i) / gate.half_life), item["supports"])
                    for d, item in supports[t].items()
                    if item["supports"] is not None
                ]
                total = sum(w for w, _ in weights)
                good = sum(w for w, hit in weights if hit)
                gain = sum(
                    item["weight"] * 2 ** ((d - i) / gate.half_life) * item["advantage"]
                    for d, item in supports[t].items()
                )
                check(
                    i - draft["trained_through"] >= gate.validation_days
                    and len(weights) >= gate.minimum_predictions
                    and total >= gate.min_effective
                    and total * total / sum(w * w for w, _ in weights) >= gate.min_effective
                    and good / total >= gate.min_precision
                    and (active is None or gain >= gate.update_gain),
                    "premature offer",
                )
                check(
                    math.isclose(good / total, offer["prediction"]["precision"]), "incorrect confidence"
                )
                offers[i] = offer
        reply = day["reply"]
        check(day["offer"] == (i in offers), "exposure mismatch")
        if reply is not None:
            options = (
                (Choice.UPDATE, Choice.KEEP, Choice.STOP) if active else (Choice.ACCEPT, Choice.DECLINE)
            )
            check(
                (i in offers and reply in options)
                or (i not in offers and active and reply == Choice.DISABLE),
                "unauthorized review transition",
            )
            choices[reply] += 1
            if reply in (Choice.ACCEPT, Choice.UPDATE):
                approved += 1
                active = approved
                prior = offers[i]["rule"]
            if reply in (Choice.KEEP, Choice.STOP, Choice.DECLINE):
                blocked[tuple(offers[i]["rule"][k] for k in ("mode", "trigger", "target"))] = (
                    i + gate.rejection_pause
                )
            if reply in (Choice.STOP, Choice.DISABLE):
                active = None
                prior = None
                prior_stop = i
        else:
            check(not day["offer"], "missing review from ideal user")
        check(day["next_version"] == active, "incorrect version after review")
        check(
            (day["adoption"] is None and not offers)
            or (offers and math.isclose(day["adoption"], approved / len(offers))),
            "confounded adoption",
        )
    return choices, offers


def score(house, service, days):
    choices, offers = validate(days, service.journal, service.gate, house.panel.data["indoor"])
    out = Counter()
    out["homes"] = 1
    out["days"] = len(days)
    out["eligible"] = sum(d["eligible"] for d in days)
    out["exposed"] = len(offers)
    out["home_exposed"] = int(bool(offers))
    out["adopted"] = len(service.versions)
    out["home_adopted"] = int(bool(service.versions))
    out["proposed_updates"] = sum(o["replaces"] is not None for o in offers.values())
    out["candidates"] = service.number
    out["precision_sum"] = sum(o["prediction"]["precision"] for o in offers.values())
    out["expired"] = sum(e["kind"] == "expire" for e in service.journal)
    out["fallbacks"] = sum(
        bool(e["draft"]["fallbacks"]) for e in service.journal if e["kind"] == "candidate"
    )
    for reply in Choice:
        out[reply.value] = choices[reply]
    out["kwh"] = sum(d["kwh"] for d in days)
    out["baseline_kwh"] = float(house.kwh.sum())
    out["extra_cost"] = sum(d["extra_cost"] for d in days)
    change = house.profile.change
    shifted = change >= 0 and days[change]["version"] is not None
    out["active_during_change"] = int(shifted)
    when = None
    offers_by_trial = {d["trial"] for d in days if d["offer"]}
    for actual, hidden in zip(days, house.cases, strict=True):
        out["natural"] += hidden.wish.on
        out["activatable"] += hidden.wish.on and actual["eligible"]
        out["active_days"] += actual["version"] is not None
        if actual["trial"] in offers_by_trial and actual["candidate"] != Mode.OFF:
            out["shadow_truth_count"] += 1
            out["shadow_truth_hits"] += matches(
                actual["candidate"], actual["candidate_target"], hidden.wish
            )
        if actual["action"] != Mode.OFF:
            correct = matches(actual["action"], actual["target"], hidden.wish)
            out["actions"] += 1
            out["successful"] += correct
            out["same_mode"] += actual["action"] == hidden.wish.mode
            out["exact"] += (
                actual["action"] == hidden.wish.mode and actual["target"] == hidden.wish.target
            )
            out["unwanted"] += not hidden.wish.on
            out["unobserved_wrong"] += not correct and actual["origin"] in (
                Signal.MASKED,
                Signal.UNKNOWN,
            )
            out["corrections"] += actual["origin"] in (Signal.ADJUST, Signal.QUICK_STOP)
            out["masked"] += actual["origin"] == Signal.MASKED
        if shifted and when is None and actual["day"] >= change and actual["reply"] == Choice.UPDATE:
            when = actual["day"] - change
    out["later_update"] = int(when is not None)
    return {
        "counts": dict(out),
        "first_offer": min(offers) + 1 if offers else None,
        "update_after_change_days": when,
    }
