"""Three matched worlds on fresh seeds, crash safe and kept apart from earlier runs."""

import argparse
from collections import Counter
from functools import cache

import numpy as np
from homelearn.runtime import digest, environment, read, save, seed_for, signature

from . import ROOT, RUNS
from .building import solve
from .chains import BELL, CONTACT, STOVE, paired_matches, sequence
from .cohort import cases
from .contract import publish, verify_public
from .devices import appliances
from .diary import person_days
from .dining import prepare, serve
from .freshness import candidate_age
from .layout import AWAY, CLEAN, COOK, DAY, EAT, FETCH, LAUNDRY, OUT, PREP, SHOWER, WASH, Case
from .life import check_life, lives
from .panel import analyse, minute_panel
from .report import EVIDENCE, analysis_identity
from .run import LOCK, files, identity
from .sensors import catalog, observe
from .variation import choices, integrate, stove, weekly
from .visibility import interrupted

PLAN = read(ROOT / "followup.json")
MODULES = ("dining", "variation", "experiment", "diary", "visibility", "freshness")
BASE = RUNS / "followup"
FROZEN = EVIDENCE / "followup_freeze.json"


def inputs():
    if read(LOCK) != identity():
        raise ValueError("changed base")
    return dict(
        generator=signature(identity()),
        sources=files(MODULES),
        plan=signature(PLAN),
        statistics=analysis_identity(),
    )


@cache
def jobs(panel):
    if panel not in ("pilot", "check"):
        raise ValueError(panel)
    prior = {c.seed for key in ("paired", "replication", "development") for c in cases(key)}
    if panel == "check":
        prior.update(c.seed for c in jobs("pilot"))
    cfg = PLAN[panel]
    values = tuple(
        Case(cfg["prefix"] + f"{i + 1:04d}", seed_for(PLAN["id"], cfg["seed"], i), cfg["days"], panel)
        for i in range(cfg["households"])
    )
    seeds = {c.seed for c in values}
    if seeds & prior or len(seeds) != len(values):
        raise ValueError("repeated world seed")
    return values


def folders(c):
    return BASE / "private" / c.group / c.key, BASE / "public" / c.group / c.key


def validate_isolation(base, d, meals):
    before = base.life
    after = d.life
    if not (
        np.array_equal(before.zone == OUT, after.zone == OUT)
        and np.array_equal(before.task[before.members :], after.task[before.members :])
    ):
        raise ValueError("changed attendance")
    protected = np.isin(before.task, [AWAY, COOK, PREP, SHOWER, WASH, LAUNDRY, FETCH, CLEAN, EAT])
    if np.any(protected & (before.task != after.task)):
        raise ValueError("moved commitment")
    for name in (
        "living.router.clients",
        "bath.shower.flow",
        "balcony.washer.watts",
        "kitchen.dishwasher.watts",
        "kitchen.rice.watts",
        "living.vacuum.watts",
    ):
        if not np.array_equal(base[name], d[name]):
            raise ValueError("unscheduled device change " + name)
    completion = (before.task == EAT).any(axis=0)
    for m in meals:
        if not np.all(after.task[m.member, m.table : m.end] == EAT):
            raise ValueError("missing new meal")
        if m.cooked >= 0 and not (0 < m.start - m.cooked <= 26 * 60 and completion[m.cooked]):
            raise ValueError("surplus without source")
        if m.kind == "delivery" and not d[CONTACT][m.start]:
            raise ValueError("missing arrival")
        if m.kind == "reheat" and not d["kitchen.microwave.watts"][m.start : m.table].any():
            raise ValueError("missing electricity")


def receipt_counts(obs, rings, owner):
    truth = rings[owner] * 60
    out = {}

    def events(key):
        arr = obs.packets[obs.packets["channel"] == obs.channels()[key]]
        return arr["received_s"][arr["value"] > 0]

    bell, door = events(BELL), events(CONTACT)
    readings = obs.packets[obs.packets["channel"] == obs.channels()[STOVE]]
    t, power = readings["received_s"], readings["value"]
    age = candidate_age(bell, door, t, power)
    if not np.array_equal(age <= 25, sequence(bell, door, t, power, 60)):
        raise ValueError("detector change")
    for limit in (25, 42):
        detected = bell[age <= limit]
        out[f"reports_{limit}"] = len(detected)
        out[f"hits_{limit}"] = paired_matches(truth, detected, 120)
    return out


def event_counts(b, obs):
    bells, seq, owner = interrupted(b.loads)
    n = int(owner.sum())
    found = obs is not None and {BELL, CONTACT, STOVE}.issubset(obs.channels())
    captures = (
        receipt_counts(obs, bells, owner)
        if found
        else dict(reports_25=0, hits_25=0, reports_42=0, hits_42=0)
    )
    return dict(
        bells=len(bells),
        same_actor=n,
        detected=int(seq.sum()),
        both=int((seq & owner).sum()),
        installed=int(found),
        receivable=n if found else 0,
        **captures,
    )


def evaluate(b):
    row, hourly, _ = analyse(minute_panel(b))
    return dict(home=row, hours=hourly, diary=person_days(b.loads.life))


def simulate(case):
    original = lives(case)
    check_life(original)
    base = appliances(original)
    building = solve(base)
    baseline = evaluate(building)
    equipped = {BELL, CONTACT, STOVE}.issubset(p.name for p in catalog(building))
    baseline["events"] = event_counts(building, observe(building) if equipped else None)
    del building
    meals, servings = serve(original)
    routine = weekly(meals)
    d = stove(prepare(base, routine, servings))
    validate_isolation(base, d, servings)
    del base, original, meals
    middle = evaluate(solve(d))
    adjusted = integrate(d, choices(routine))
    final = evaluate(adjusted)
    transmit = case.group == "check"
    observed = observe(adjusted) if transmit or equipped else None
    final["events"] = event_counts(adjusted, observed)
    if final["events"]["installed"] != int(equipped):
        raise ValueError("affected sensor installation")
    if middle["diary"] != final["diary"]:
        raise ValueError("AC intervention changed the schedule")
    stock = Counter(m.kind for m in servings)
    synthesis = {k: stock[k] for k in ("reheat", "saved", "simple", "delivery")}
    synthesis.update(
        delivery_bell=sum(m.bell >= 0 for m in servings),
        after_return=sum(m.arrived >= 0 for m in servings),
        late_return=sum(m.arrived >= 0 and m.arrived % DAY >= 1230 for m in servings),
        additional=len(servings),
    )
    published = {}
    if transmit:
        _, public = folders(case)
        published = dict(
            hashes=publish(public, observed), rows=len(observed.packets), channels=len(observed.probes)
        )
    return dict(
        arms=dict(base=baseline, routine=middle, shared=final), meals=synthesis, transmission=published
    )


def inspect(case, tag, full=False):
    private, public = folders(case)
    saved = read(private / "result.json")
    if (
        saved["identity"] != tag
        or saved["home"] != case.key
        or saved["checksum"] != signature(saved["data"])
    ):
        raise ValueError("mismatched household")
    result = saved["data"]
    receipt = result["transmission"]
    if case.group == "check":
        if full:
            rows = verify_public(public, case.days * DAY * 60, receipt["hashes"])
            if rows != receipt["rows"] or len(read(public / "channels.json")) != receipt["channels"]:
                raise ValueError("packet accounting")
        elif any(digest(public / f) != value for f, value in receipt["hashes"].items()):
            raise ValueError("public packet digest")
    if set(result["arms"]) != set(PLAN["arms"]) or result["meals"]["additional"] != sum(
        result["meals"][k] for k in ("reheat", "saved", "simple", "delivery")
    ):
        raise ValueError("coverage")
    return result


def run(panel, verify=False):
    locked = inputs()
    if panel == "check" and (not FROZEN.exists() or read(FROZEN) != locked):
        raise ValueError("freeze inputs before checking the new household seeds")
    tag = signature(locked)
    total = 0
    hashes = {}
    for n, case in enumerate(jobs(panel), 1):
        file = folders(case)[0] / "result.json"
        if not verify and not file.exists():
            data = simulate(case)
            save(file, dict(identity=tag, home=case.key, checksum=signature(data), data=data))
            del data
        result = inspect(case, tag, verify)
        hashes[case.key] = digest(file)
        total += result["transmission"].get("rows", 0)
        if n == 1 or n % 10 == 0 or n == len(jobs(panel)):
            print(panel, "verification" if verify else "run", n, case.key, total, flush=True)
    if inputs() != locked:
        raise ValueError("changed inputs")
    path = BASE / "private" / panel / "complete.json"
    manifest = dict(identity=tag, homes=hashes, packets=total)
    if verify:
        if read(path)["result"] != manifest:
            raise ValueError("bad manifest")
    else:
        save(path, dict(environment=environment(), result=manifest))
    print(panel, signature(hashes))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("panel", choices=["pilot", "freeze", "check"])
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if args.panel == "freeze":
        config = inputs()
        if FROZEN.exists() and read(FROZEN) != config:
            raise ValueError("check cohort already frozen")
        save(FROZEN, config)
        print(signature(config))
    else:
        run(args.panel, args.verify)
