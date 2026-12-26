"""Paired synthetic robustness experiment. Only the final arm publishes gateway observations."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from itertools import repeat

import numpy as np
from homelearn.runtime import digest, read, save, seed_for, signature

from . import ROOT, RUNS, integrated, reconsider
from .adjustments import TARGET, messages, reconcile, sessions
from .building import SET
from .cohort import cases
from .contract import publish, verify_public
from .evenings import revise
from .experiment import evaluate, jobs
from .exposure import disconnect
from .fieldcheck import weeks
from .layout import DAY, Case
from .report import EVIDENCE
from .rhythms import summary
from .run import files
from .sensors import observe
from .variation import choices, integrate
from .waterstudy import homes

PLAN = read(ROOT / "variation.json")
LOCK = EVIDENCE / "variation_freeze.json"
BASE = RUNS / "variation"


def inputs():
    parent = integrated.identity()
    if read(integrated.FROZEN) != parent:
        raise ValueError("wrong parent")
    return dict(
        parent=signature(parent),
        plan=signature(PLAN),
        sources=files(("variant", "evenings", "reconsider", "adjustments", "rhythms")),
    )


@cache
def cohort(group):
    if group not in ("study", "probe"):
        raise ValueError("unknown group")
    used = {x.seed for x in homes()}
    for gen, groups in (
        (cases, ("development", "paired", "replication")),
        (jobs, ("pilot", "check")),
        (integrated.cases, ("practice", "audit")),
    ):
        used.update(x.seed for key in groups for x in gen(key))
    if group == "study":
        used.update(c.seed for c in cohort("probe"))
    cfg = PLAN[group]
    all_cases = tuple(
        Case(f"{cfg['prefix']}{i + 1:04d}", seed_for(PLAN["id"], cfg["seed"], i), cfg["days"], group)
        for i in range(cfg["homes"])
    )
    if len({c.seed for c in all_cases} - used) != len(all_cases):
        raise ValueError("reused seed")
    return all_cases


def paths(c):
    return BASE / "private" / c.group / (c.key + ".json"), BASE / "public" / c.group / c.key


def parity(old, new):
    if not np.array_equal(old.climate, new.climate) or not np.array_equal(old.watts, new.watts):
        raise ValueError("reference integrator diverged")
    if old.electricity.keys() != new.electricity.keys() or any(
        not np.array_equal(x, new.electricity[k]) for k, x in old.electricity.items()
    ):
        raise ValueError("power balance mismatch")


def diagnostics(b, who=None, *, final=False):
    events, season = sessions(b, who)
    channel = messages(b)
    row = dict(
        stat=evaluate(b),
        events=events,
        season=season,
        visibility=[reconcile(b.op(SET), channel, t) for t in (120, 600)],
    )
    if final:
        return row, channel
    return row


def appliance_use(b, arm):
    d = b.loads
    timing = summary(d)
    return dict(
        year=integrated.activity(b),
        supper={k: timing[k] for k in ("tv_sup", "supper", "supper_days", "viewing_days")},
        weekly=list(weeks(d, arm)),
    )


def simulate(c):
    (unused, d), plans = integrated.worlds(c)
    del unused
    a, b, k = PLAN["arms"]
    requests = choices(d.life)
    loads = {}
    data = {}
    base = integrate(d, requests)
    data[a] = diagnostics(base)
    loads[a] = appliance_use(base, a)
    del base
    alternative, log = revise(d, plans)
    if not np.array_equal(requests, choices(alternative.life)):
        raise ValueError("changed bedroom opportunities")
    del d
    frozen = integrate(alternative, requests)
    replay, edits = reconsider.solve(alternative, requests, reference=True)
    parity(frozen, replay)
    del replay
    loads[b] = appliance_use(frozen, b)
    data[b] = diagnostics(frozen, edits)
    del frozen
    mobile, who = reconsider.solve(alternative, requests)
    data[k], target = diagnostics(mobile, who, final=True)
    obs, _ = disconnect(mobile, observe(mobile))
    index = obs.channels().get(TARGET)
    if (target is None) != (index is None) or (
        target is not None and not np.array_equal(target, obs.packets[obs.packets["channel"] == index])
    ):
        raise ValueError("target channel mismatch")
    receipt = {}
    if c.group == "study":
        receipt = dict(
            hashes=publish(paths(c)[1], obs), packets=len(obs.packets), channels=len(obs.probes)
        )
    return dict(arms=data, loads=loads, perturbations=log, receipt=receipt)


def generate(c, stamp):
    path, _ = paths(c)
    if not path.exists():
        value = simulate(c)
        save(path, dict(home=c.key, stamp=stamp, data=value, checksum=signature(value)))
    return c.key


def inspect(c, stamp, full=False):
    path, public = paths(c)
    x = read(path)
    if x["home"] != c.key or x["stamp"] != stamp or signature(x["data"]) != x["checksum"]:
        raise ValueError("record mismatch " + c.key)
    marker = x["data"]["receipt"]
    if c.group == "study":
        if full:
            if (
                verify_public(public, c.days * DAY * 60, marker["hashes"]) != marker["packets"]
                or len(read(public / "channels.json")) != marker["channels"]
            ):
                raise ValueError("packet mismatch")
        elif any(digest(public / f) != v for f, v in marker["hashes"].items()):
            raise ValueError("changed packet")
    elif marker or public.exists():
        raise ValueError("probe must remain private")
    return x["data"]


def check(group, full=False):
    stamp = signature(inputs())
    records = {}
    count = channels = 0
    for i, c in enumerate(cohort(group), 1):
        row = inspect(c, stamp, full)
        records[c.key] = digest(paths(c)[0])
        count += row["receipt"].get("packets", 0)
        channels += row["receipt"].get("channels", 0)
        if full and (i == 1 or i % 20 == 0):
            print("checked", group, i, count, flush=True)
    if group == "study" and set(p.name for p in (BASE / "public" / group).iterdir()) != set(records):
        raise ValueError("unexpected public partition")
    return dict(stamp=stamp, homes=records, packets=count, channels=channels)


def run(group, verify, workers):
    cfg = inputs()
    if group == "study" and cfg != read(LOCK):
        raise ValueError("source or plan changed")
    path = BASE / "private" / group / "complete.json"
    if not verify:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for i, key in enumerate(pool.map(generate, cohort(group), repeat(signature(cfg))), 1):
                if i == 1 or i % 10 == 0 or i == len(cohort(group)):
                    print("generated", group, i, key, flush=True)
    marker = check(group, verify)
    if inputs() != cfg:
        raise ValueError("changed sources")
    if verify:
        if read(path) != marker:
            raise ValueError("completion mismatch")
    else:
        save(path, marker)
    print(
        "verified" if verify else "complete", len(marker["homes"]), marker["packets"], signature(marker)
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("group", choices=("freeze", "study", "probe"))
    cli.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if args.group == "freeze":
        cfg = inputs()
        if LOCK.exists() and read(LOCK) != cfg:
            raise ValueError("already frozen")
        save(LOCK, cfg)
        print(signature(cfg))
    else:
        run(args.group, args.verify, args.workers)
