"""Three possible replies to a single update. Only the user reply changes, never a frozen study."""

import argparse
from collections import Counter
from dataclasses import asdict

from homelearn.loop import SOURCES, Experiment, read_trace
from homelearn.runtime import read, save, signature, source_signature
from homelearn.sandbox.replay import Household, replay
from homelearn.sandbox.verify import score
from homelearn.service.engine import Service
from homelearn.service.policy import Builder
from homelearn.service.types import Choice, Signal
from homelearn.storage import intact, settings
from homelearn.studies.summary import table_csv

OPTIONS = (Choice.UPDATE, Choice.KEEP, Choice.STOP)


class SingleReply(Service):
    def __init__(self, key, plan, day, reply):
        super().__init__(key, Builder(plan.algorithm, plan.book), plan.gate)
        self.branch_day = day
        self.reply = reply

    def review(self, choice):
        if self.day == self.branch_day:
            if not self.pending or not self.active or choice not in OPTIONS:
                raise ValueError("selected day is not an update")
            choice = self.reply
        super().review(choice)


def branch(house, plan, reference, day, reply):
    key = house.profile.home.id
    if reference["home"] != key or not 0 <= day < len(house.cases) - 1 or reply not in OPTIONS:
        raise ValueError("invalid reply or date")
    service = SingleReply(key, plan, day, reply)
    days, feedback = replay(house, service)
    # The frozen simulator's projection stores the default reviewer's choice. Only the
    # state machine knows the actual input, also recorded by its immutable review event.
    original = days[day]["reply"]
    days[day]["reply"] = reply.value
    trace = {
        "home": key,
        "days": days,
        "journal": service.journal,
        "versions": [asdict(v) for v in service.versions],
        "interventions": feedback,
    }
    score(house, service, days)
    baseline = reference["days"]
    prior_fields = (
        "action",
        "target",
        "origin",
        "version",
        "trial",
        "candidate",
        "candidate_target",
        "precision",
    )
    if (
        original != baseline[day]["reply"]
        or days[:day] != baseline[:day]
        or any(days[day][k] != baseline[day][k] for k in prior_fields)
    ):
        raise ValueError("earlier decisions changed")
    if original == reply and signature(trace) != signature(reference):
        raise ValueError("original choice did not exactly reproduce the original trace")
    return trace


def describe(trace, day):
    following = trace["days"][day + 1 :]
    v = following[0]["version"]
    versions = {r["number"]: r["rule"] for r in trace["versions"]}
    rows = []
    for d in following:
        rows.append(
            {
                "day": d["day"] + 1,
                "version": d["version"],
                "action": d["action"],
                "target": d["target"],
                "observed": d["origin"],
                "known_mode": d["known_mode"],
                "known_target": d["known_target"],
                "offered": d["offer"],
                "reply": d["reply"],
                "next_version": d["next_version"],
            }
        )
    first = rows[:30]
    signals = Counter(row["observed"] for row in first)
    return {
        "next_version": v,
        "rule": versions.get(v),
        "days": len(first),
        "actions": sum(r["action"] != "off" for r in first),
        "manual": signals[Signal.MANUAL],
        "adjusted": signals[Signal.ADJUST] + signals[Signal.QUICK_STOP],
        "reviews": [{"day": r["day"], "reply": r["reply"]} for r in rows if r["reply"]],
        "daily": rows,
        "digest": signature(trace),
    }


def case(cohort, plan, key, day):
    folder = plan.path(cohort)
    marker = read(folder / "reports" / (key + ".json"))
    if not intact(folder, marker["files"]):
        raise ValueError("damaged baseline")
    reference = read_trace(folder, key)
    home = Household.load(cohort, int(key[1:]) - 1)
    user = reference["days"][day]
    if user["reply"] not in OPTIONS:
        raise ValueError("choose a day with an update offer")
    (prior,) = [v for v in reference["versions"] if v["number"] == user["version"]]
    (offer,) = [r["offer"] for r in reference["journal"] if r["kind"] == "offer" and r["day"] == day]
    return {
        "home": key,
        "day": day + 1,
        "original": user["reply"],
        "prior": prior["rule"],
        "candidate": offer["rule"],
        "policy": marker["id"],
        "source": source_signature(*SOURCES, "reports/branches.py"),
        "paths": {r.value: describe(branch(home, plan, reference, day, r), day) for r in OPTIONS},
    }


def choose(cohort, plan):
    for key in read(cohort.path / "loops" / "common.json")["panel"]:
        record = read_trace(plan.path(cohort), key)
        for d in record["days"]:
            if d["reply"] == Choice.UPDATE:
                return key, d["day"]
    raise ValueError("no accepted update in comparison panel")


def study(cohort, verify=False, home=None, day=None):
    plan = Experiment.load("statistics")
    target = cohort.path / "exploratory"
    if home is None and day is None:
        key, t = choose(cohort, plan)
    else:
        if not (home and home.startswith("H") and home[1:].isdigit() and day and 1 <= day < cohort.days):
            raise ValueError("expected both a household and a 1-based update day")
        key, t = cohort.key(int(home[1:]) - 1), day - 1
        target = target / "custom" / key / str(day)
    result = case(cohort, plan, key, t)
    if verify:
        if result != read(target / "branches.json"):
            raise ValueError("branched reviews changed")
    else:
        save(target / "branches.json", result)
        table_csv(
            target / "branches.csv",
            [{"choice": choice, **d} for choice, arm in result["paths"].items() for d in arm["daily"]],
        )
    print(
        cohort.name,
        key,
        t + 1,
        {k: (v["actions"], v["manual"], v["reviews"]) for k, v in result["paths"].items()},
        flush=True,
    )
    return signature(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohorts", nargs="+", choices=["year", "blind"])
    parser.add_argument("--home")
    parser.add_argument("--day", type=int)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    for label in args.cohorts:
        study(settings(label), args.verify, args.home, args.day)
