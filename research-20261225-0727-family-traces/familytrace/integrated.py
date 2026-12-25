"""Matched end-to-end worlds for the combined routines and partial reporting study."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from itertools import repeat

import numpy as np
from homelearn.runtime import digest, read, save, seed_for, signature

from . import ROOT, RUNS
from .bathing import SHOWER_METER
from .building import TANK_W
from .cohort import cases as previous
from .contract import publish, verify_public
from .devices import appliances
from .dining import prepare, serve
from .experiment import FROZEN as FOLLOWUP_FREEZE
from .experiment import evaluate, inputs, jobs, validate_isolation
from .exposure import disconnect, six_room_motion
from .fieldcheck import links, weeks
from .handover import by_person
from .housework import FRIDGE, INLET, RICE, TV_W, WASHER, routines
from .layout import DAY, EAT, KITCHEN, LIVING, SHOWER, Case, edges, rises
from .life import check_life, lives
from .report import EVIDENCE
from .run import files
from .sensors import observe
from .variation import choices, integrate, stove, weekly
from .waterstudy import FREEZE as WATER_FREEZE
from .waterstudy import homes, version

PLAN = read(ROOT / "integrated.json")
FROZEN = EVIDENCE / "integrated_handover_freeze.json"
BASE = RUNS / "integrated_by_person"


def identity():
    parent = inputs()
    water = version()
    if read(FOLLOWUP_FREEZE) != parent or read(WATER_FREEZE) != water:
        raise ValueError("parent source mismatch")
    return dict(
        parent=signature(parent),
        water=signature(water),
        protocol=signature(PLAN),
        source=files(("integrated", "housework", "exposure", "fieldcheck", "handover")),
    )


@cache
def cases(panel):
    if panel not in ("practice", "audit"):
        raise ValueError(panel)
    cfg = PLAN[panel]
    used = {x.seed for x in homes()}
    used.update(x.seed for k in ("pilot", "check") for x in jobs(k))
    used.update(x.seed for k in ("development", "paired", "replication") for x in previous(k))
    if panel == "audit":
        used.update(x.seed for x in cases("practice"))
    rows = tuple(
        Case(cfg["prefix"] + f"{i + 1:04d}", seed_for(PLAN["id"], cfg["seed"], i), cfg["days"], panel)
        for i in range(cfg["homes"])
    )
    if len({c.seed for c in rows} - used) != len(rows):
        raise ValueError("overlapping seeds")
    return rows


def targets(c):
    return BASE / "private" / c.group / (c.key + ".json"), BASE / "public" / c.group / c.key


def paired(d, y):
    if not np.array_equal(choices(d.life), choices(y.life)):
        raise ValueError("changed AC opportunities")
    if not np.array_equal(d.exterior, y.exterior) or not np.array_equal(d.window, y.window):
        raise ValueError("changed weather or windows")
    water = (y[INLET].astype(float) - d[INLET]) + (y[SHOWER_METER].astype(float) - d[SHOWER_METER])
    if not np.allclose(y["home.water.flow"].astype(float) - d["home.water.flow"], water, atol=4e-6):
        raise ValueError("unexplained water")
    for key in ("entry.contact.open", "bath.tap.flow", "kitchen.hob.watts", "living.router.clients"):
        if not np.array_equal(d[key], y[key]):
            raise ValueError("unrelated device changed")
    if not (
        np.array_equal(d.life.task == EAT, y.life.task == EAT)
        and np.array_equal(d.life.task == SHOWER, y.life.task == SHOWER)
    ):
        raise ValueError("moved meals or shower visits")


def activity(b):
    d = b.loads
    task = d.life.task[: d.life.members]
    eating = (task == EAT).any(axis=0)
    tv = d[TV_W] > 0
    showers = (task == SHOWER).any(axis=0)
    water = d[SHOWER_METER] > 0
    rice = d[RICE] > 50
    start, end = edges(rice)
    done = end[end < d.life.n]
    table = np.unique(np.concatenate([rises(person == EAT) for person in task]))
    j = table.searchsorted(done)
    before = j < len(table)
    aligned = (table[j[before]] - done[before] <= 30).sum()
    if (water & ~showers).any():
        raise ValueError("unoccupied shower")
    return dict(
        **links(d),
        days=d.life.case.days,
        meal_min=int(eating.sum()),
        tv_min=int(tv.sum()),
        tv_during_meals=int((eating & tv).sum()),
        tv_no_audience=int((tv & (d.awake[:, LIVING] == 0)).sum()),
        rice=len(start),
        rice_complete=len(done),
        next_meal_30=int(aligned),
        rice_without_operator=int((d.awake[start, KITCHEN] == 0).sum()),
        washes=len(rises(d[WASHER] > 0)),
        openings=len(rises(d[FRIDGE])),
        fridge_alone=int((d.awake[rises(d[FRIDGE]), KITCHEN] == 0).sum()),
        shower_visits=len(by_person(d.life).start),
        water_draws=len(rises(water)),
        water_min=int(water.sum()),
        litres=float(d[SHOWER_METER].sum(dtype=float)),
        heater_kwh=float(b.op(TANK_W).sum(dtype=float) / 60000),
    )


def worlds(c):
    src = lives(c)
    check_life(src)
    base = appliances(src)
    meals, servings = serve(src)
    d = stove(prepare(base, weekly(meals), servings))
    validate_isolation(base, d, servings)
    y, plans = routines(d, servings)
    paired(d, y)
    return (d, y), plans


def simulate(c):
    pair, plans = worlds(c)
    rows = {}
    for name, d in zip(PLAN["arms"], pair, strict=True):
        b = integrate(d, choices(d.life))
        a = activity(b)
        rows[name] = dict(stat=evaluate(b), annual=a, weeks=list(weeks(d, name)))
        if name == "shared":
            del b
            continue
        if a["rice"] != len(plans) or a["rice_without_operator"] or a["fridge_alone"]:
            raise ValueError("unattended manual action")
        obs, meter = disconnect(b, observe(b))
        motion = six_room_motion(b, obs)
        record = {}
        if c.group == "audit":
            record = dict(
                hashes=publish(targets(c)[1], obs), packets=len(obs.packets), channels=len(obs.probes)
            )
    return dict(rows=rows, meter=meter, motion=motion, transmission=record)


def inspect(c, tag, full=False):
    path, public = targets(c)
    item = read(path)
    result = item["data"]
    if item["tag"] != tag or item["home"] != c.key or item["checksum"] != signature(result):
        raise ValueError(c.key)
    if c.group == "audit":
        receipt = result["transmission"]
        if full:
            if (
                verify_public(public, c.days * DAY * 60, receipt["hashes"]) != receipt["packets"]
                or len(read(public / "channels.json")) != receipt["channels"]
            ):
                raise ValueError("public schema")
        elif any(digest(public / k) != h for k, h in receipt["hashes"].items()):
            raise ValueError("packet digest")
    return result


def generate_case(c, tag):
    path, _ = targets(c)
    if not path.is_file():
        data = simulate(c)
        save(path, dict(home=c.key, tag=tag, data=data, checksum=signature(data)))
    return c.key


def run(panel, verify, workers=1):
    stamp = identity()
    if panel == "audit" and (not FROZEN.is_file() or read(FROZEN) != stamp):
        raise ValueError("freeze before audit")
    tag = signature(stamp)
    hashes = {}
    packets = channels = 0
    if workers > 1 and not verify:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for i, home in enumerate(pool.map(generate_case, cases(panel), repeat(tag)), 1):
                if i == 1 or i % 10 == 0:
                    print(panel, "generated", i, home, flush=True)
    for i, c in enumerate(cases(panel), 1):
        path, _ = targets(c)
        if not verify and workers == 1:
            generate_case(c, tag)
        row = inspect(c, tag, verify)
        hashes[c.key] = digest(path)
        packets += row["transmission"].get("packets", 0)
        channels += row["transmission"].get("channels", 0)
        if i == 1 or i % 10 == 0 or i == len(cases(panel)):
            print(panel, "verify" if verify else "run", i, c.key, packets, flush=True)
    if stamp != identity():
        raise ValueError("sources changed")
    status = dict(tag=tag, homes=hashes, packets=packets, channels=channels)
    marker = BASE / "private" / panel / "complete.json"
    if verify:
        if read(marker) != status:
            raise ValueError("completion mismatch")
    else:
        save(marker, status)
    print(panel, signature(status))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("practice", "freeze", "audit"))
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    if args.action == "freeze":
        cfg = identity()
        if FROZEN.exists() and read(FROZEN) != cfg:
            raise ValueError("already frozen")
        save(FROZEN, cfg)
        print(signature(cfg))
    else:
        run(args.action, args.verify, args.workers)
