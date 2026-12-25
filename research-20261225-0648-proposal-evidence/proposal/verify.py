"""Post-freeze checks using raw Parquet columns, without Tracker or the follow-up scorer."""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from homelearn.runtime import configure, digest, read, save, signature
from homelearn.storage import inventory

from . import EVIDENCE, ROOT, RUNS, UPSTREAM
from .freeze import check
from .learner import CUTS
from .panel import read_home
from .policy import FOLLOW, METHODS, NEXT, WINDOW, legacy

BRIDGE = ROOT.parent / "research-20261225-0648-household-realism" / "runs" / "bridge"
GROUPS = ("repeat-standard", "repeat-alternate", "bridge")


def ready():
    marker = BRIDGE / "READY.json"
    m = read(marker)
    if m["split"] != "test" or m["homes"] != 512 or len(m["files"]) != 512:
        raise ValueError("unexpected bridge split")
    if m["files"] != inventory(BRIDGE, sorted(BRIDGE.glob("test/examples/H*.parquet"))):
        raise ValueError("bridge input mismatch")
    return dict(
        lock=check(),
        ready=digest(marker),
        **{k: m[k] for k in ("fingerprints", "homes", "version", "clock", "population")},
    )


def examples(group):
    return (BRIDGE / "test" if group == "bridge" else UPSTREAM / "runs" / group) / "examples"


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def masks(columns, condition, trigger, heat):
    indoor = columns["indoor"]
    mask = (columns["eligibility"] == "eligible") & (
        (indoor <= trigger) if heat else (indoor >= trigger)
    )
    if condition:
        op = "<=" if "<=" in condition else ">"
        name, value = condition.split(op)
        require(CUTS[name] == float(value), "invalid cut point")
        field = columns[name]
        mask &= (field <= float(value)) if op == "<=" else (field > float(value))
    return mask


def verify_home(job):
    path, offers = job
    columns = (
        "day",
        "tick",
        "start_ready",
        "indoor",
        "start",
        "mode",
        "setpoint",
        "eligibility",
        *CUTS,
    )
    raw = pq.ParquetFile(path).read(columns=list(columns), use_threads=False)
    col = {k: raw[k].to_numpy() for k in columns}
    day, tick, start, mode, target = (col[k] for k in ("day", "tick", "start", "mode", "setpoint"))
    eligible = col["eligibility"] == "eligible"
    known = np.isfinite(start)
    require(
        np.array_equal(day, np.arange(365)) and (tick[eligible] // 144 == day[eligible]).all(), path
    )
    require(((tick[eligible] % 144 >= 99) & (tick[eligible] % 144 <= 124)).all(), path)
    require(np.array_equal(col["start_ready"], np.where(known, tick + 7, -1)), path)
    require(not (known & ~eligible).any() and np.isin(start[known], [0, 1]).all(), path)
    opened = start == 1
    require(np.array_equal(np.isfinite(mode), opened) and np.isin(mode[opened], [0, 1]).all(), path)
    require(np.array_equal(np.isfinite(target), opened), path)
    base = {}
    sample = Counter()
    for origin in (1, 181):
        period = (day >= origin - 1) & (day < origin - 1 + WINDOW + FOLLOW)
        n = int((period & known).sum())
        yes = int((period & opened).sum())
        base[origin] = (n, yes)
    if offers is None:
        result = legacy(read_home(path), path.stem)
        sample["year_day"] = result.day + 1 if result else -1
    else:
        for record in offers:
            tag, method = record["origin"], record["method"]
            require(record["demand"] == base[tag][1], (path, "denominator"))
            if not np.isfinite(record["day"]):
                continue
            date = tag + int(record["day"]) - 2
            require(0 < record["born"] < record["day"] <= WINDOW, (path, "clock"))
            heat = record["mode"] == "heat"
            active = masks(col, record["condition"], record["trigger"], heat)
            past = active & known & (day > tag + record["born"] - 2) & (day <= date)
            require(int(past.sum()) == record["valid_n"], (path, "verification count"))
            require((col["start_ready"][past] < (date + 1) * 144).all(), (path, "late"))
            fired = active & known & (day > date) & (day <= date + FOLLOW)
            idx = np.flatnonzero(fired)[:NEXT]
            difference = np.abs(target - record["target"])
            success = opened & (mode == int(heat)) & (difference <= 1)
            expected = dict(
                n=len(idx),
                hit=success[idx].sum(),
                quiet=(start[idx] == 0).sum(),
                starts=opened[idx].sum(),
                correct=(mode[idx] == int(heat)).sum(),
                mae=np.nansum(difference[idx]),
                exact=(difference[idx] == 0).sum(),
                wins=int((success & past).sum()),
                follow_hits=(success & fired).sum(),
                follow_triggers=fired.sum(),
            )
            if len(idx):
                expected["first"] = int(success[idx[0]])
            for k, v in expected.items():
                require(record[k] == v, (path, method, k, v, record[k]))
            sample["offers"] += 1
            sample["triggers"] += len(idx)
    return base, sample


def check_closed(group, offline):
    folder = RUNS / f"closed-{group}-500"
    require(read(folder / "identity.json")["lock"] == check(), "wrong simulator model")
    data = pd.read_csv(folder / "homes.csv")
    require((data.offers <= 3).all() and (data.yes == data.accept + data.accept_update).all(), "answer")
    require(
        (data.offers == data.yes + data.decline + data.reject_update + data.reject_original).all(),
        "unanswered",
    )
    require((data.demand.groupby(data.home).nunique() == 1).all(), "different latent streams")
    require((data.silent_miss <= data.actions - data.hit).all(), "silent misses")
    ref = offline[(offline.origin == 1) & (offline.method.isin(["legacy15", "logit", "beta"]))]
    joined = ref[["home", "method", "day"]].merge(data, on=["home", "method"], validate="one_to_one")
    observed = joined["first"].where(joined["first"] <= WINDOW)
    require(
        len(joined) == 1500 and (joined.day.fillna(-1) == observed.fillna(-1)).all(), "replay prefix"
    )
    return len(joined)


def verify(group, pool):
    files = sorted(examples(group).glob("H*.parquet"))
    checksum = signature([(p.name, digest(p)) for p in files])
    if group == "year":
        expected = pd.read_csv(UPSTREAM / "runs/year/loops/statistics/households.csv").set_index("home")
        require(checksum == read(EVIDENCE / "model.json")["data"], "changed year")
        homes = {p.stem: None for p in files}
    else:
        folder = RUNS / group
        identity = read(folder / "identity.json")
        require(identity["data"] == checksum and identity["lock"] == check(), "source mismatch")
        data = pd.read_csv(folder / "offers.csv", keep_default_na=True)
        data["condition"] = data.condition.fillna("")
        require(
            len(data) == len(files) * 2 * len(METHODS)
            and not data.duplicated(["home", "method", "origin"]).any(),
            "household coverage",
        )
        homes = {h: rows.to_dict("records") for h, rows in data.groupby("home")}
    counts = Counter()
    follow = {1: [], 181: []}
    batch = pool.map(verify_home, ((p, homes[p.stem]) for p in files), chunksize=8)
    for path, (base, sample) in zip(files, batch, strict=True):
        if group == "year":
            require(
                sample["year_day"] == expected.first_offer.fillna(-1).loc[path.stem],
                "prior first offer",
            )
            counts["legacy_days_matched"] += 1
        else:
            counts.update(sample)
        for k, v in base.items():
            follow[k].append(v)
    if group in GROUPS[:2]:
        counts["offline_replay_matched"] = check_closed(group, data)
    for origin, values in follow.items():
        n, yes = np.array(values).T
        yield dict(
            group=group,
            origin=origin,
            homes=len(files),
            known=n.sum(),
            started=yes.sum(),
            natural_rate=yes.sum() / n.sum(),
            median_starts=np.median(yes),
            below15=(yes < 15).sum(),
            median_opportunities=np.median(n),
            zero=(yes == 0).sum(),
        )
    print(group, dict(counts), flush=True)
    save(
        RUNS / "audit" / (group + ".json"),
        dict(checks=counts, checksum=checksum, homes=len(files), lock=check()),
    )


if __name__ == "__main__":
    configure()
    bridge = ready()
    save(RUNS / "bridge" / "ready-verified.json", bridge)
    with ProcessPoolExecutor(3, initializer=configure) as pool:
        rows = [row for group in ("year", *GROUPS) for row in verify(group, pool)]
    frame = pd.DataFrame(rows)
    print(frame.to_string(index=False))
    frame.to_csv(RUNS / "audit" / "frequency.csv", index=False, float_format="%.8f")
