"""Within-household contrasts for the supplementary worlds. All errors are against public aggregates."""

import argparse

import numpy as np
import pandas as pd
from homelearn.runtime import digest, read, save, signature

from .contrast import hourly_values, intervals, metric_table, ratio, references, weights
from .experiment import BASE, FROZEN, PLAN, folders, inputs, inspect, jobs
from .report import EVIDENCE, checksum, csv
from .run import files

TARGET = (
    "sjl_negative",
    "sjl_over_60",
    "runtime_le_2.53_days",
    "runtime_ge_105.19_days",
    "winter_c",
    "winter_heat_h",
    "hot_home",
    "hot_occupied_home",
    "hot_present",
    "ac_hours",
    "work_sleep",
    "free_sleep",
    "work_wake",
    "free_wake",
    "peak_c",
    "low_c",
    "starts",
    "others",
    "five_any",
    "five_first",
    "five_mode",
    "follow",
    "again",
    "full",
    "hit_scorable",
    "actor_not_primary",
    "living_silent",
    "net_kwh",
)


def measurements(panel):
    cfg = inputs()
    if panel == "check" and cfg != read(FROZEN):
        raise ValueError("sources changed")
    obj = read(BASE / "private" / panel / "complete.json")
    stamp = obj["result"]
    if stamp["identity"] != signature(cfg):
        raise ValueError("tag")
    results = []
    case_list = jobs(panel)
    if set(stamp["homes"]) != {c.key for c in case_list}:
        raise ValueError("wrong cohort")
    for c in case_list:
        folder, _ = folders(c)
        if digest(folder / "result.json") != stamp["homes"][c.key]:
            raise ValueError("changed record")
        result = inspect(c, stamp["identity"])
        rooms = [x["home"] for x in result["arms"].values()]
        for key in ("home", "members", "station", "days", "hot_out", "washes", "wash_kwh", "shower_l"):
            if len({h[key] for h in rooms}) != 1:
                raise ValueError((c.key, key))
        results.append(result)
    if sum(r["transmission"].get("rows", 0) for r in results) != stamp["packets"]:
        raise ValueError("packet count")
    summary = dict(
        identity=stamp["identity"],
        households=len(results),
        packets=stamp["packets"],
        channels=sum(r["transmission"].get("channels", 0) for r in results),
        result_set=signature(stamp["homes"]),
        environment=obj["environment"],
    )
    return results, summary


def compute(items, W):
    homes = pd.DataFrame([v["home"] for v in items])
    x, spec = metric_table(homes)
    hours = pd.DataFrame([dict(home=v["home"]["home"], **row) for v in items for row in v["hours"]])
    measures, curves = hourly_values(hours, W, homes.home.tolist())
    units = dict.fromkeys(measures, "pp")
    for key, unit, a, b in spec:
        if key not in TARGET:
            continue
        num = x[a].to_numpy(float)
        den = x[b].to_numpy(float) if b else np.ones(len(x))
        if not np.isfinite(num).all():
            raise ValueError(key)
        measures[key] = ratio(W @ num, W @ den) * (100 if unit == "%" else 1)
        units[key] = unit
    for scope in ("all_day_home", "part_day_home"):
        subset = pd.DataFrame([next(t for t in v["diary"] if t["scope"] == scope) for v in items])
        for k in ("no_meal", "meal_minutes", "quiet_minutes"):
            key = scope + "_" + k
            measures[key] = ratio(W @ subset[k].to_numpy(), W @ subset.person_days.to_numpy()) * (
                100 if k == "no_meal" else 1
            )
            units[key] = "%" if k == "no_meal" else "min/person/day"
    return measures, units, curves


def contrast(rows):
    arms = PLAN["arms"]
    W = weights(len(rows))
    streams = {}
    curves = []
    for arm in arms:
        x, units, c = compute([r["arms"][arm] for r in rows], W)
        streams[arm] = x
        curves.append(c.assign(arm=arm))
    numbers = []
    anchors = references()
    for key, unit in units.items():
        q = dict(metric=key, unit=unit)
        for name in arms:
            q[name] = streams[name][key][0]
        for a, b, prefix in [
            ("base", "routine", "routine"),
            ("routine", "shared", "ac"),
            ("base", "shared", "total"),
        ]:
            delta = streams[b][key] - streams[a][key]
            q[prefix + "_change"] = delta[0]
            q[prefix + "_lo"], q[prefix + "_hi"], q[prefix + "_draws"] = intervals(delta)
        if key in anchors:
            ref, source = anchors[key]
            q.update(reference=ref, source=source)
            diff = abs(streams["shared"][key] - ref) - abs(streams["base"][key] - ref)
            q.update(error_change=diff[0], error_lo=intervals(diff)[0], error_hi=intervals(diff)[1])
        numbers.append(q)
    return pd.DataFrame(numbers), pd.concat(curves, ignore_index=True)


def summarize(rows):
    count, series = contrast(rows)
    daily = pd.DataFrame(
        [dict(arm=arm, **v) for r in rows for arm, x in r["arms"].items() for v in x["diary"]]
    )
    totals = daily.groupby(["arm", "scope"], sort=True, as_index=False).sum()
    events = pd.DataFrame(
        [dict(arm=arm, **x["events"]) for r in rows for arm, x in r["arms"].items() if "events" in x]
    )
    log = events.groupby("arm", sort=True, as_index=False).sum()
    stats = []
    for arm in PLAN["arms"]:
        df = pd.DataFrame([r["arms"][arm]["home"] for r in rows])
        stats.append(
            dict(
                arm=arm,
                homes=len(df),
                days=df.days.sum(),
                ac_lt_hour=int(df.ac_hours.lt(1).sum()),
                ac_never=int(df.ac_hours.eq(0).sum()),
                hour_q10=df.ac_hours.quantile(0.1),
                hour_median=df.ac_hours.median(),
                hour_q90=df.ac_hours.quantile(0.9),
                heat_homes=int(df.heat_h.gt(0).sum()),
                peak_c=df.peak_c.max(),
                low_c=df.low_c.min(),
                high_occupied_min=df.hot_present.sum(),
                all_starts=df.starts.sum(),
                others=df.others.sum(),
                five_any=df.five_any.sum(),
                five_mode=df.five_mode.sum(),
                follow=df.follow.sum(),
                again=df.again.sum(),
                full=df.full.sum(),
            )
        )
    return dict(
        contrast=count,
        hour=series,
        person=totals,
        interruptions=log,
        extremes=pd.DataFrame(stats),
        meals=pd.DataFrame([r["meals"] for r in rows]).sum().to_frame().T,
    )


def main(panel):
    entries, receipt = measurements(panel)
    tables = summarize(entries)
    folder = EVIDENCE if panel == "check" else BASE / "pilot_summary"
    info = {}
    for key, df in tables.items():
        path = folder / ("followup_" + key + ".csv")
        csv(path, df)
        info[path.name] = checksum(path)
    save(
        folder / "followup.json",
        dict(panel=panel, tables=info, batch=receipt, analysis=files(("followup",))),
    )
    print(tables["extremes"].to_string(index=False))
    print(tables["interruptions"].to_string(index=False))
    sample = tables["contrast"]
    show = sample.reference.notna() | sample.metric.str.contains("all_day_home")
    print(
        sample.loc[show, ["metric", "base", "routine", "shared", "reference"]]
        .round(2)
        .to_string(index=False)
    )


def verify():
    m = read(EVIDENCE / "followup.json")
    if (
        read(FROZEN) != inputs()
        or m["batch"]["identity"] != signature(inputs())
        or m["analysis"] != files(("followup",))
    ):
        raise ValueError("source mismatch")
    if m["panel"] != "check" or m["batch"]["households"] != len(jobs("check")):
        raise ValueError("wrong comparison")
    if any(checksum(EVIDENCE / name) != s for name, s in m["tables"].items()):
        raise ValueError("digest mismatch")
    daily = pd.read_csv(EVIDENCE / "followup_person.csv")
    for scope, grp in daily.groupby("scope"):
        if (
            grp.person_days.nunique() != 1
            or not (grp.no_meal + grp.one_meal + grp.at_least_two == grp.person_days).all()
        ):
            raise ValueError(scope)
    seq = pd.read_csv(EVIDENCE / "followup_interruptions.csv")
    if seq.installed.nunique() != 1 or (seq.both > seq.same_actor).any():
        raise ValueError("inconsistent coverage")
    results = pd.read_csv(EVIDENCE / "followup_contrast.csv")
    if not np.allclose(
        results.routine_change + results.ac_change, results.total_change, atol=1e-6, equal_nan=True
    ):
        raise ValueError("decomposition")
    print("verified", m["batch"]["households"], "matched new homes", signature(m["tables"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("panel", choices=["pilot", "check", "verify"])
    name = cli.parse_args().panel
    if name == "verify":
        verify()
    else:
        main(name)
