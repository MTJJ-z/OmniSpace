"""Post-lock comparison with the ACMR household diary. Never used by the generator."""

import argparse
from datetime import date

import numpy as np
import pandas as pd
from homelearn.runtime import digest, read, save, signature

from . import RUNS
from .devices import appliances
from .diary import person_days, transitions
from .dining import prepare, serve
from .experiment import BASE, FROZEN, folders, inputs, jobs, validate_isolation
from .layout import DAY, EAT, OUT, rises
from .life import lives
from .report import EVIDENCE, checksum, csv
from .run import files
from .variation import stove, weekly

# ACMR, Jan 2014, table 17 (p. 28), S8 (p. 206). Index on a non-leap year.
OCTOBER = (date(2013, 10, 19) - date(2013, 1, 1)).days
SIZE = (17, 84, 114)
# Key, proxy denominator, published value, sample, PDF page.
ANCHORS = (
    ("fridge_opens_day", "all", 4.5, 215, 98),
    ("washer_starts", "all", 4.08, 215, 99),
    ("washer_0_2_pct", "all", 29.3, 215, 99),
    ("washer_3_4_pct", "all", 36.7, 215, 99),
    ("tv_starts", "tv", 9.3, 213, 101),
    ("tv_days", "tv", 6.4, 213, 101),
    ("tv_hours", "tv", 25.7, 213, 102),
    ("rice_starts", "rice", 7.10, 205, 114),
    ("rice_days", "rice", 5.6, 205, 114),
    ("rice_minutes", "rice", 212.2, 205, 115),
    ("microwave_starts", "microwave", 5.89, 164, 119),
    ("microwave_days", "microwave", 4.5, 164, 119),
    ("microwave_minutes", "microwave", 24.5, 164, 120),
    ("microwave_minutes", "owners", 22.4, 179, 120),
    ("microwave_active_pct", "owners", 100 * 164 / 179, 179, 120),
)
PATHS = {
    "fridge": "kitchen.fridge.open",
    "washer": "balcony.washer.watts",
    "tv": "living.tv.watts",
    "rice": "kitchen.rice.watts",
    "microwave": "kitchen.microwave.watts",
}


def daily(on):
    """Count starts once even if a device runs across midnight or into the diary week."""
    starts = np.bincount(rises(on) // DAY, minlength=len(on) // DAY)
    minutes = on.reshape(-1, DAY).sum(axis=1)
    return starts, minutes


def windows(day_of_year, present):
    """Use contiguous observed days only. Do not splice the end of a trace onto its beginning."""
    if len(day_of_year) != 365 or not np.all(np.diff(day_of_year.astype(int)) % 365 == 1):
        raise ValueError("expected one consecutive non-leap year")
    offset = int(np.flatnonzero(day_of_year == OCTOBER)[0])
    if 0 < offset <= 358:
        yield "oct19", offset
        if present[:, offset : offset + 7].all(axis=1).any():
            yield "oct19_present", offset
    for t in range(1, 359, 7):
        yield "year", t


def weeks(d, arm):
    life = d.life
    present = (life.zone[: life.members].reshape(life.members, -1, DAY)[:, :, 1020:] != OUT).any(axis=2)
    usage = {
        k: daily(d[path] > (50 if k == "rice" else 0)) for k, path in PATHS.items() if path in d.signals
    }
    for panel, t in windows(life.calendar["day_of_year"][::144], present):
        week = slice(t, t + 7)
        x = dict(home=life.case.key, arm=arm, panel=panel, size=min(life.members, 3), offset=t)
        for k, (starts, minutes) in usage.items():
            x[k + "_starts"] = int(starts[week].sum())
            x[k + "_days"] = int(np.count_nonzero(minutes[week]))
            x[k + "_minutes"] = int(minutes[week].sum())
        x["fridge_opens_day"] = x["fridge_starts"] / 7
        x["washer_0_2_pct"] = 100 * int(x["washer_starts"] <= 2)
        x["washer_3_4_pct"] = 100 * int(3 <= x["washer_starts"] <= 4)
        x["tv_hours"] = x["tv_minutes"] / 60
        if "microwave" in usage:
            x["microwave_active_pct"] = 100 * int(x["microwave_minutes"] > 0)
        yield x


def links(d):
    life = d.life
    dinner = (life.task[: life.members] == EAT).all(axis=0).reshape(-1, DAY)[:, 990:]
    _, times = transitions(d)
    delay = times["ring_then_pickup_7"]
    rings = rises(life.flags["bell"])
    return dict(
        multi_days=life.case.days if life.members > 1 else 0,
        shared_days=int(dinner.any(axis=1).sum()) if life.members > 1 else 0,
        bells=len(rings),
        scorable_bells=int(((rings > 25) & (rings + 13 < life.n)).sum()),
        **{f"delay_{k}": int((delay == k).sum()) for k in range(1, 8)},
    )


def replay(c, tag, expected):
    path = folders(c)[0] / "result.json"
    if digest(path) != expected:
        raise ValueError("invalid experiment record")
    record = read(path)
    if record["home"] != c.key or record["identity"] != tag:
        raise ValueError(c.key)
    src = lives(c)
    base = appliances(src)
    meals, servings = serve(src)
    shared = stove(prepare(base, weekly(meals), servings))
    validate_isolation(base, shared, servings)
    if record["data"]["meals"]["additional"] != len(servings):
        raise ValueError("replay differs from locked study")
    for arm, d in (("base", base), ("shared", shared)):
        if record["data"]["arms"][arm]["diary"] != person_days(d.life):
            raise ValueError((c.key, arm))
        yield list(weeks(d, arm)), dict(arm=arm, **links(d))


def poststratify(sizes):
    """Assign household size weights before, not after conditioning on use or ownership."""
    count = np.bincount(sizes, minlength=4)[1:]
    if len(count) != len(SIZE) or np.any(count == 0) or (sizes < 1).any():
        raise ValueError("missing size stratum")
    return (np.array(SIZE) / count)[sizes - 1]


def comparison(df):
    rows = []
    for (panel, arm), x in df.groupby(["panel", "arm"], sort=True):
        w = poststratify(x["size"].to_numpy())
        for metric, group, value, n, page in ANCHORS:
            if group == "all":
                choose = np.ones(len(x), bool)
            elif group == "owners":
                choose = x.microwave_minutes.notna().to_numpy()
            else:
                choose = (x[group + "_minutes"] > 0).to_numpy()
            y = x.loc[choose, metric]
            if not len(y):
                if group in ("owners", "microwave") and arm == "base":
                    continue
                raise ValueError((panel, group))
            if not np.isfinite(y).all():
                raise ValueError("missing values")
            rows.append(
                dict(
                    panel=panel,
                    arm=arm,
                    metric=metric,
                    denominator=group,
                    actual_weeks=len(y),
                    homes=x.loc[choose, "home"].nunique(),
                    raw=y.mean(),
                    adjusted=np.average(y, weights=w[choose]),
                    reference=value,
                    reference_n=n,
                    page=page,
                )
            )
    return pd.DataFrame(rows)


def source():
    if read(FROZEN) != inputs():
        raise ValueError("followup changed")
    batch = read(EVIDENCE / "followup.json")["batch"]
    if batch["identity"] != signature(inputs()):
        raise ValueError("batch identity")
    return dict(batch=batch["result_set"], analysis=files(("fieldcheck",)))


def run():
    tag = source()
    trial = read(BASE / "private/check/complete.json")["result"]
    if signature(trial["homes"]) != tag["batch"] or trial["identity"] != signature(inputs()):
        raise ValueError("wrong cohort")
    rows, counts = [], []
    for i, c in enumerate(jobs("check"), 1):
        for w, signals in replay(c, trial["identity"], trial["homes"][c.key]):
            rows.extend(w)
            counts.append(signals)
        if i == 1 or i % 20 == 0 or i == len(jobs("check")):
            print(i, c.key, flush=True)
    df = pd.DataFrame(rows)
    csv(RUNS / "diagnostics/diary_weeks.csv", df)
    tables = {
        "appliances": comparison(df),
        "sample": df[df.arm == "base"]
        .groupby(["panel", "size"], as_index=False)
        .agg(homes=("home", "nunique"), weeks=("home", "count")),
        "timing": pd.DataFrame(counts).groupby("arm", as_index=False).sum(),
    }
    if tag != source():
        raise ValueError("source changed")
    meta = {}
    for name, frame in tables.items():
        p = EVIDENCE / ("diary_" + name + ".csv")
        csv(p, frame)
        meta[p.name] = checksum(p)
    save(EVIDENCE / "diary.json", dict(source=tag, tables=meta))
    verify()


def verify():
    receipt = read(EVIDENCE / "diary.json")
    if receipt["source"] != source() or any(
        checksum(EVIDENCE / k) != v for k, v in receipt["tables"].items()
    ):
        raise ValueError("checksum")
    results = pd.read_csv(EVIDENCE / "diary_appliances.csv")
    x = results[results.denominator == "all"]
    totals = pd.read_csv(EVIDENCE / "diary_sample.csv").groupby("panel").weeks.sum()
    if totals["year"] != len(jobs("check")) * 52 or not 0 < totals.oct19_present <= totals.oct19 <= len(
        jobs("check")
    ):
        raise ValueError("week count")
    if not (x.actual_weeks == x.panel.map(totals)).all():
        raise ValueError("denominator mismatch")
    same = results[results.metric.str.startswith(("washer", "tv", "rice"))]
    if (
        not (same.groupby(["panel", "metric"])[["raw", "adjusted", "actual_weeks"]].nunique() == 1)
        .all()
        .all()
    ):
        raise ValueError("protected devices moved")
    t = pd.read_csv(EVIDENCE / "diary_timing.csv").set_index("arm")
    b = pd.read_csv(EVIDENCE / "followup_interruptions.csv").set_index("arm")
    if not t.scorable_bells.equals(b.bells) or (t.filter(like="delay_").sum(axis=1) > t.bells).any():
        raise ValueError("bell count")
    print("verified", len(results), "historical diary comparisons", signature(receipt["tables"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "verify"))
    (run if parser.parse_args().action == "run" else verify)()
