"""Compare clocks on identical households. Event-based denominators are explicit in every rate."""

import argparse

import numpy as np
import pandas as pd
from homelearn.runtime import read, save, signature

from . import integrated
from .contrast import intervals, ratio, weights
from .fieldcheck import comparison
from .followup import compute
from .jointreport import diary_delta
from .report import EVIDENCE, checksum, csv
from .run import files
from .variant import BASE, LOCK, PLAN, check, cohort, inputs, inspect

A, B, C = PLAN["arms"]


def get_records(group):
    if read(LOCK) != inputs():
        raise ValueError("unfrozen generation")
    receipt = read(BASE / "private" / group / "complete.json")
    if check(group) != receipt:
        raise ValueError("incomplete group")
    cases = cohort(group)
    data = [inspect(c, receipt["stamp"]) for c in cases]
    for c, home in zip(cases, data, strict=True):
        raw = [home["arms"][k]["stat"]["home"] for k in (A, B, C)]
        if any(y["home"] != c.key for y in raw):
            raise ValueError("paired home")
        for key in (
            "members",
            "days",
            "station",
            "shower_l",
            "hot_out",
            "entry_days",
            "work_sleep",
            "free_wake",
        ):
            if len({y[key] for y in raw}) != 1:
                raise ValueError("moved calendar " + key)
        local = home["loads"]
        q = home["perturbations"]
        before, after = local[A]["year"], local[B]["year"]
        if (
            before["rice"] - after["rice"] != q["skipped"]
            or before["washes"] - after["washes"] != q["sorting"]
        ):
            raise ValueError("missing load")
        for k in (A, B, C):
            instance = home["arms"][k]
            e = instance["events"]
            if e["all_starts"] != instance["stat"]["home"]["starts"] + instance["stat"]["home"]["others"]:
                raise ValueError("start classification")
            if e["all_starts"] != e["boundary"] + e["runs"] or e["changes"] != len(e["delays"]):
                raise ValueError("censoring")
            if k != C and (e["multiple"] or e["another"] or e["changes"] != e["at_60"]):
                raise ValueError("unexpected earlier rules")
            for v in instance["visibility"]:
                if v["all_edits"] != e["changes"] + e["censored_changes"]:
                    raise ValueError("censored visibility")
    summary = dict(
        stamp=receipt["stamp"],
        cohort=signature(receipt["homes"]),
        homes=len(cases),
        channels=receipt["channels"],
        packets=receipt["packets"],
    )
    return data, summary


def quantiles(values):
    if not values:
        return {}
    return {
        k: x
        for k, x in zip(
            ("p10", "median", "p90", "maximum"), np.quantile(values, [0.1, 0.5, 0.9, 1]), strict=True
        )
    }


def paired(metrics, unit, order):
    rows = []
    for left, right in zip(order[:-1], order[1:], strict=True):
        for key in metrics[left]:
            a, b = metrics[left][key], metrics[right][key]
            lo, hi, draws = intervals(b - a)
            rows.append(
                dict(
                    before=left,
                    after=right,
                    metric=key,
                    unit=unit[key],
                    start=a[0],
                    end=b[0],
                    delta=b[0] - a[0],
                    lo=lo,
                    hi=hi,
                    draws=draws,
                )
            )
    return pd.DataFrame(rows)


def rates(frame, W, spec):
    return {
        name: 100 * ratio(W @ frame[top].to_numpy(float), W @ frame[bottom].to_numpy(float))
        for name, top, bottom in spec
    }


def climate(data, W):
    spells, observed, seasonal, health = [], [], [], []
    metrics = {}
    for arm in PLAN["arms"]:
        worlds = [home["arms"][arm] for home in data]
        metrics[arm], unit, _ = compute([x["stat"] for x in worlds], W)
        homes = pd.DataFrame([x["stat"]["home"] for x in worlds])
        keys = [
            "days",
            "starts",
            "others",
            "five_any",
            "five_mode",
            "follow",
            "again",
            "full",
            "hot_minutes",
            "hot_present",
        ]
        health.append(
            dict(
                arm=arm, **homes[keys].sum().to_dict(), peak_c=homes.peak_c.max(), low_c=homes.low_c.min()
            )
        )
        e = pd.DataFrame([x["events"] for x in worlds])
        delays = [t for row in e.delays for t in row]
        spells.append(dict(arm=arm, **e.drop(columns="delays").sum().to_dict(), **quantiles(delays)))
        metrics[arm].update(
            rates(
                e,
                W,
                (
                    ("changed_run", "any_change", "runs"),
                    ("multi_change_run", "multiple", "runs"),
                    ("at_60", "at_60", "changes"),
                    ("different_operator", "another", "changes"),
                    ("same_start_person_repeat", "same_repeat", "same_person"),
                    ("other_start_person_repeat", "new_repeat", "new_person"),
                ),
            )
        )
        for deadline in (120, 600):
            v = pd.DataFrame([r for x in worlds for r in x["visibility"] if r["limit"] == deadline])
            stats = v.drop(columns="limit").sum().to_dict()
            observed.append(
                dict(
                    arm=arm,
                    limit_s=deadline,
                    **stats,
                    spurious=stats["reported"] - stats["linked"],
                    missed=stats["equipped"] - stats["linked"],
                )
            )
            metrics[arm].update(
                rates(
                    v,
                    W,
                    (
                        (f"recall_all_{deadline}", "linked", "all_edits"),
                        (f"recall_equipped_{deadline}", "linked", "equipped"),
                        (f"precision_{deadline}", "linked", "reported"),
                    ),
                )
            )
        for season in ("summer", "winter"):
            g = pd.DataFrame([r for x in worlds for r in x["season"] if r["period"] == season])
            duration = [t for row in g.duration for t in row]
            seasonal.append(
                dict(
                    arm=arm,
                    **g.drop(columns=["period", "duration"]).sum().to_dict(),
                    period=season,
                    **quantiles(duration),
                )
            )
            metrics[arm].update(
                rates(
                    g,
                    W,
                    (
                        (season + "_two_h_or_less", "under_two_h", "runs"),
                        (season + "_fixed_five_plus", "fixed_start", "five_starts"),
                        (season + "_usual_25_26", "mode_25_26", "users"),
                        (season + "_start_24_28", "start_24_28", "runs"),
                        (season + "_minutes_24_28", "active_24_28", "minutes"),
                        (season + "_start_below_20", "low", "runs"),
                    ),
                )
            )
            for k in ("set_sum", "start_temp"):
                name = season + ("_initial_target" if k == "set_sum" else "_room_at_start")
                metrics[arm][name] = ratio(W @ g[k].to_numpy(), W @ g.runs.to_numpy())
                unit[name] = "C"
    for key in metrics[A]:
        unit.setdefault(key, "%")
    return dict(
        episodes=pd.DataFrame(spells),
        visible=pd.DataFrame(observed),
        season=pd.DataFrame(seasonal),
        ac=paired(metrics, unit, PLAN["arms"]),
        totals=pd.DataFrame(health),
    )


def chores(data, W):
    raw = []
    action = []
    metrics = {}
    for arm in (A, B):
        world = [home["loads"][arm] for home in data]
        w = pd.DataFrame([r for row in world for r in row["weekly"]])
        raw.append(w)
        y = pd.DataFrame([r["year"] | r["supper"] for r in world])
        metrics[arm] = rates(
            y,
            W,
            (
                ("meal_start_in_30", "next_meal_30", "rice_complete"),
                ("supper_tv", "tv_sup", "supper"),
                ("tv_no_one_awake", "tv_no_audience", "tv_min"),
                ("multi_shared", "shared_days", "multi_days"),
            ),
        )
        action.append(dict(arm=arm, **y.sum().to_dict()))
    numeric = pd.DataFrame([x["perturbations"] for x in data])
    changes = numeric.sum().to_dict() | {k + "_homes": int((numeric[k] > 0).sum()) for k in numeric}
    used = pd.concat(raw, ignore_index=True)
    groups = used.groupby(["panel", "size"], as_index=False).home.nunique()
    full = [g for g, v in groups.groupby("panel") if set(v["size"]) == {1, 2, 3}]
    if not full:
        raise ValueError("no comparable strata")
    used = used[used.panel.isin(full)]
    # Reuse the exact previous estimator with the two corresponding arms.
    alpha, beta = integrated.PLAN["arms"]
    previous = used.assign(arm=used.arm.replace({A: alpha, B: beta}))
    diff = diary_delta(previous)
    if not diff.empty:
        diff = diff.rename(columns={alpha: A, beta: B})
    tables = dict(
        chores=pd.DataFrame(action),
        coupling=paired(metrics, dict.fromkeys(metrics[A], "%"), (A, B)),
        sample=groups,
        diary=comparison(used),
    )
    if not diff.empty:
        tables["differences"] = diff
    return tables, changes


def scripts():
    return files(("variantreport", "jointreport", "followup"))


def run(group):
    data, counts = get_records(group)
    w = weights(len(data))
    tasks, changes = chores(data, w)
    out = EVIDENCE if group == "study" else BASE / "probe_report"
    tables = {}
    for key, df in (tasks | climate(data, w)).items():
        dest = out / ("variation_" + key + ".csv")
        csv(dest, df)
        tables[dest.name] = checksum(dest)
        if key in ("coupling", "visible", "episodes", "totals"):
            print(df.round(4).to_string(index=False))
    save(
        out / "variation.json",
        dict(summary=counts, modifications=changes, tables=tables, scripts=scripts()),
    )
    verify(group)


def verify(group="study"):
    out = EVIDENCE if group == "study" else BASE / "probe_report"
    x = read(out / "variation.json")
    meta = x["summary"]
    if (
        read(LOCK) != inputs()
        or signature(inputs()) != meta["stamp"]
        or x["scripts"] != scripts()
        or len(cohort(group)) != meta["homes"]
    ):
        raise ValueError("changed study")
    if any(checksum(out / k) != v for k, v in x["tables"].items()):
        raise ValueError("table hash")

    def load(name):
        return pd.read_csv(out / ("variation_" + name + ".csv"))

    if group == "study":
        if (
            meta["packets"] <= 0
            or meta["channels"] <= 0
            or "variation_differences.csv" not in x["tables"]
        ):
            raise ValueError("incomplete export")
        if set(load("sample").panel) != {"oct19", "oct19_present", "year"} or len(load("sample")) != 9:
            raise ValueError("incomplete strata")
        q = load("differences")
        if not np.allclose(q[B] - q[A], q.delta, atol=1e-7):
            raise ValueError("diary pairing")
    e = load("episodes").set_index("arm")
    if (
        set(e.index) != {A, B, C}
        or not e.homes.eq(meta["homes"]).all()
        or not (e.all_starts == e.runs + e.boundary).all()
    ):
        raise ValueError("incorrect spells")
    if (
        (e["multiple"] > e.any_change).any()
        or (e.any_change > e.runs).any()
        or (e.another > e.changes).any()
    ):
        raise ValueError("edits exceed events")
    v = load("visible")
    if not (
        (v.linked + v.spurious == v.reported)
        & (v.linked + v.missed == v.equipped)
        & (v.linked <= v.equipped)
    ).all():
        raise ValueError("unmatched reports")
    for k, g in v.groupby("arm"):
        if (
            not (g.all_edits == e.at[k, "changes"] + e.at[k, "censored_changes"]).all()
            or not g.sort_values("limit_s").linked.is_monotonic_increasing
        ):
            raise ValueError("change boundary")
    t = load("chores").set_index("arm")
    if not (
        t.rice_without_operator.eq(0).all()
        and t.fridge_alone.eq(0).all()
        and t.rice[A] - t.rice[B] == x["modifications"]["skipped"]
        and t.washes[A] - t.washes[B] == x["modifications"]["sorting"]
    ):
        raise ValueError("staged programs")
    for key in ("ac", "coupling"):
        d = load(key)
        if not np.allclose(d.end - d.start, d.delta, atol=2e-6, equal_nan=True):
            raise ValueError("paired effects")
    print("verified", group, meta, signature(x["tables"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("group", choices=("probe", "study", "verify"))
    group = cli.parse_args().group
    if group == "verify":
        verify()
    else:
        run(group)
