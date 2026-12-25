"""Fixed bathroom visits, alternative water patterns and independent receipt-only event counting."""

import argparse

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, seed_for, signature
from homelearn.world.house import stream
from realism.climate import month

from . import ROOT, RUNS
from .bathing import SHOWER_METER, WATER, Visits, active_minutes, segmentation, water_patterns
from .building import TANK_C, TANK_W, solve
from .cohort import cases
from .devices import appliances
from .experiment import jobs
from .layout import DAY, Case
from .life import check_life, lives
from .report import EVIDENCE, checksum, csv
from .run import LOCK, files, identity
from .sensors import RADIO, _measure, _outages, _recovery, _send, catalog

PLAN = read(ROOT / "water.json")
FREEZE = EVIDENCE / "water_freeze.json"
FOLDER = RUNS / "water"


def version():
    if identity() != read(LOCK):
        raise ValueError("frozen base changed")
    return dict(base=signature(identity()), source=files(("bathing", "waterstudy")), plan=signature(PLAN))


def homes():
    group = tuple(
        Case(f"W{i + 1:04d}", seed_for(PLAN["id"], PLAN["seed"], i), PLAN["days"], "water")
        for i in range(PLAN["homes"])
    )
    used = {c.seed for p in ["development", "paired", "replication"] for c in cases(p)}
    used.update(c.seed for p in ["pilot", "check"] for c in jobs(p))
    seeds = {c.seed for c in group}
    if used & seeds or len(seeds) != len(group):
        raise ValueError("overlapping groups")
    return group


def receipts(b):
    """Project the unchanged gateway model to the two installed water channels."""
    c = b.loads.life.case
    n = c.days * DAY
    gateway = _outages(n, stream(c.seed, "gateway"), 18, True)
    for index, p in enumerate(catalog(b)):
        if p.name in (SHOWER_METER, WATER):
            radio = RADIO[p.link]
            local = _outages(n, stream(c.seed, "outage/" + p.link + "/" + p.device), radio.interval)
            events, _ = _send(_measure(b, p), p, index, c.seed, *_recovery(local | gateway))
            yield p.name, events[np.argsort(events["received_s"], kind="stable")]


def volume(b, visits):
    d = b.loads
    n = d.life.n
    v = visits.full(n)
    a, z = v.start, v.end
    flow = d[SHOWER_METER]
    wet = flow > 0

    def totals(x):
        q = np.r_[0.0, np.cumsum(x, dtype=float)]
        return q[z] - q[a]

    use = totals(wet)
    if np.any(use <= 0):
        raise ValueError("empty visit")
    water = totals(flow)
    months = month(d.life.calendar["day_of_year"][::144])
    outdoor = d.exterior[:, 0].reshape(-1, DAY).mean(axis=1, dtype=float)
    sums = np.bincount(months, weights=outdoor, minlength=13)
    coverage = np.bincount(months, minlength=13)[1:]
    monthly = np.divide(sums[1:], coverage, out=np.full(12, np.nan), where=coverage > 0)
    climate = monthly[months[a // DAY] - 1]
    heat = b.op(TANK_W) > 0
    tail = heat[z]
    flow_under = totals(wet & (b.op(TANK_C) < 39))
    rows = []
    for scope, ok in [
        ("year", np.full(len(a), True)),
        ("monthly_15.8_23.7", (climate >= 15.8) & (climate <= 23.7)),
        ("monthly_15_17", (climate >= 15) & (climate < 17)),
        ("monthly_21_24", (climate >= 21) & (climate < 24)),
    ]:
        rows.append(
            dict(
                scope=scope,
                events=int(ok.sum()),
                visit_min=int((z - a)[ok].sum()),
                water_min=int(use[ok].sum()),
                litres=float(water[ok].sum()),
                tank_below_target_min=int(flow_under[ok].sum()),
                heater_on_at_exit=int(tail[ok].sum()),
            )
        )
    return rows


def one(c):
    life = lives(c)
    check_life(life)
    d = appliances(life)
    v = Visits.from_life(life)
    days = []
    flow = []
    counts = []
    inventory = None
    for name, variant in water_patterns(d, v).items():
        b = solve(variant)
        if not np.allclose(variant[WATER] - variant[SHOWER_METER], d[WATER] - d[SHOWER_METER], atol=3e-6):
            raise ValueError("unrelated water draw")
        metrics = volume(b, v)
        flow.extend(dict(arm=name, **m) for m in metrics)
        days.append(
            dict(
                arm=name,
                homes=1,
                days=c.days,
                water=float(variant[WATER].sum(dtype=float)),
                net_kwh=float(b.electricity["home.meter.net"].sum(dtype=float) / 60000),
                tank_kwh=float(b.op(TANK_W).sum(dtype=float) / 60000),
            )
        )
        signals = {"ideal_shower": variant[SHOWER_METER] >= PLAN["flow_threshold_lpm"]}
        for key, events in receipts(b):
            signals[key] = active_minutes(
                events["received_s"], events["value"], life.n, PLAN["flow_threshold_lpm"]
            )
        if inventory is not None and set(signals) != inventory:
            raise ValueError("installation changed")
        inventory = set(signals)
        for key, value in signals.items():
            for result in segmentation(value, v, PLAN["join_idle_minutes"]):
                counts.append(dict(arm=name, channel=key, homes=1, **result))
        del b
    return dict(flow=flow, counts=counts, days=days)


def aggregate(data):
    tables = {}
    for key, index in (
        ("flow", ["arm", "scope"]),
        ("counts", ["arm", "channel", "gap"]),
        ("days", ["arm"]),
    ):
        df = pd.DataFrame([r for record in data for r in record[key]])
        tables[key] = df.groupby(index, as_index=False, sort=True).sum()
    f = tables["flow"]
    f["s_per_visit"] = f.water_min * 60 / f.events
    f["l_per_visit"] = f.litres / f.events
    f["lpm"] = f.litres / f.water_min
    f["under_pct"] = 100 * f.tank_below_target_min / f.water_min
    f["exit_pct"] = 100 * f.heater_on_at_exit / f.events
    d = tables["days"]
    d["heat_per_day_kwh"] = d.tank_kwh / d.days
    t = tables["counts"]
    t["match_pct"] = 100 * t.matched / t.episodes
    t["precision_pct"] = 100 * t.matched / t.starts
    return tables


def run():
    frozen = version()
    if not FREEZE.exists() or frozen != read(FREEZE):
        raise RuntimeError("freeze before evaluating")
    tag = signature(frozen)
    records = []
    digest = {}
    for i, c in enumerate(homes(), 1):
        path = FOLDER / (c.key + ".json")
        if not path.exists():
            rows = one(c)
            save(path, dict(home=c.key, tag=tag, data=rows, checksum=signature(rows)))
        item = read(path)
        if item["home"] != c.key or item["tag"] != tag or item["checksum"] != signature(item["data"]):
            raise ValueError(c.key)
        records.append(item["data"])
        digest[c.key] = item["checksum"]
        if i % 10 == 0 or i in (1, PLAN["homes"]):
            print(i, c.key, flush=True)
    if frozen != version():
        raise RuntimeError("sources changed")
    tables = {}
    for k, frame in aggregate(records).items():
        dest = EVIDENCE / ("water_" + k + ".csv")
        csv(dest, frame)
        tables[dest.name] = checksum(dest)
    save(
        EVIDENCE / "water.json",
        dict(identity=tag, homes=len(records), digest=signature(digest), tables=tables),
    )
    verify()


def verify():
    m = read(EVIDENCE / "water.json")
    if (
        read(FREEZE) != version()
        or signature(version()) != m["identity"]
        or len(homes()) != m["homes"]
        or any(checksum(EVIDENCE / k) != h for k, h in m["tables"].items())
    ):
        raise ValueError("version")
    f = pd.read_csv(EVIDENCE / "water_flow.csv")
    c = pd.read_csv(EVIDENCE / "water_counts.csv")
    if set(f.arm) != set(PLAN["arms"]) or set(c.gap) != set(PLAN["join_idle_minutes"]):
        raise ValueError("arms")
    for col in ["events", "visit_min"]:
        if not f.groupby("scope")[col].nunique().eq(1).all():
            raise ValueError("episode alignment")
    if not f[f.arm != "continuous"].groupby("scope").water_min.nunique().eq(1).all():
        raise ValueError("timing mismatch")
    if not (
        (c.matched + c.merged_without_hit + c.no_raw_start == c.episodes).all()
        and (c.matched + c.duplicates + c.extra == c.starts).all()
        and (c.other_person <= c.merged_without_hit).all()
    ):
        raise ValueError("episode reconciliation")
    for _, g in c.groupby(["channel", "arm"]):
        if g.homes.nunique() != 1 or not g.starts.is_monotonic_decreasing:
            raise ValueError("event segmentation")
    print("verified", m["homes"], "water experiments", m["digest"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "run", "verify"])
    args = parser.parse_args()
    if args.action == "freeze":
        locked = version()
        if FREEZE.exists() and read(FREEZE) != locked:
            raise ValueError("already frozen")
        save(FREEZE, locked)
        print(signature(locked))
    elif args.action == "run":
        run()
    else:
        verify()
