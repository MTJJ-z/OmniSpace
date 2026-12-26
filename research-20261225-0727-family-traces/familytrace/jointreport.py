"""Keep marginal diary comparisons apart from joint activity and plug-ablation results."""

import argparse

import numpy as np
import pandas as pd
from homelearn.runtime import digest, read, save, signature

from . import RUNS
from .contrast import intervals, ratio, weights
from .fieldcheck import ANCHORS, SIZE, comparison
from .followup import compute
from .integrated import BASE, FROZEN, PLAN, cases, identity, inspect, targets
from .report import EVIDENCE, checksum, csv
from .run import files


def unchanged(first, homes):
    n = first["finished_homes"]
    cohort = cases("audit")
    expected = {}
    total = 0
    for c, record in zip(cohort[:n], homes[:n], strict=True):
        expected[c.key] = signature(record)
        total += record["transmission"]["packets"]
        prior = RUNS / "integrated" / "private" / "audit" / (c.key + ".json")
        if prior.is_file() and expected[c.key] != read(prior)["checksum"]:
            raise ValueError("unaffected home changed " + c.key)
    if (
        first["complete"]
        or cohort[n].key != first["first_failure"]
        or first["tag"] != signature(read(EVIDENCE / "integrated_freeze.json"))
    ):
        raise ValueError("incorrect failure receipt")
    if first["payload_digest"] != signature(expected) or first["packets"] != total:
        raise ValueError("changed prefix")
    return dict(homes=n, packets=total, checksum=signature(expected))


def collect(panel):
    tag = identity()
    if tag != read(FROZEN):
        raise ValueError("source mismatch")
    marker = read(BASE / "private" / panel / "complete.json")
    cohort = cases(panel)
    if marker["tag"] != signature(tag) or set(marker["homes"]) != {c.key for c in cohort}:
        raise ValueError("cohort mismatch")
    data = []
    for c in cohort:
        if marker["homes"][c.key] != digest(targets(c)[0]):
            raise ValueError("partition changed")
        data.append(inspect(c, marker["tag"]))
    if sum(r["transmission"].get("packets", 0) for r in data) != marker["packets"]:
        raise ValueError("receipt total")
    summary = dict(
        tag=marker["tag"],
        batch=signature(marker["homes"]),
        homes=len(data),
        packets=marker["packets"],
        channels=marker["channels"],
    )
    if panel == "audit":
        summary["unchanged"] = unchanged(read(EVIDENCE / "incomplete.json"), data)
    return summary, data


def change(x, y):
    diff = y - x
    lo, hi, draws = intervals(diff)
    return dict(shared=x[0], household=y[0], delta=diff[0], lo=lo, hi=hi, draws=draws)


def by_size(x, W):
    """Each resampled size stratum receives its external weight before conditioning on use."""
    sizes = x["size"].to_numpy()
    out = np.zeros(W.shape, float)
    for k, number in enumerate(SIZE, 1):
        part = sizes == k
        mass = W[:, part].sum(axis=1)
        if not mass[0]:
            raise ValueError("incomplete diary stratum")
        out[:, part] = number * ratio(W[:, part], mass[:, None])
    return out


def diary_delta(weekly):
    base, new = PLAN["arms"]
    paired = []
    for panel in ("oct19", "oct19_present"):
        w = weekly[weekly.panel == panel]
        if w.empty:
            continue
        a, b = [w[w.arm == arm].sort_values("home").reset_index(drop=True) for arm in (base, new)]
        if a.home.duplicated().any() or not a[["home", "size", "offset"]].equals(
            b[["home", "size", "offset"]]
        ):
            raise ValueError("unpaired diary")
        W = by_size(a, weights(len(a)))
        for metric, group, ref, _, _ in ANCHORS:

            def sample(x, metric=metric, group=group, W=W):
                if group == "all":
                    ok = np.ones(len(x), bool)
                elif group == "owners":
                    ok = x.microwave_minutes.notna().to_numpy()
                else:
                    ok = (x[group + "_minutes"] > 0).to_numpy()
                return ratio(W @ np.where(ok, x[metric], 0.0), W @ ok.astype(float))

            x, y = sample(a), sample(b)
            err = abs(y - ref) - abs(x - ref)
            paired.append(
                dict(
                    panel=panel,
                    metric=metric,
                    denominator=group,
                    n=len(a),
                    reference=ref,
                    **change(x, y),
                    error_delta=err[0],
                    error_lo=intervals(err)[0],
                    error_hi=intervals(err)[1],
                )
            )
    return pd.DataFrame(paired)


def effects(data):
    scores = {}
    W = weights(len(data))
    rows = []
    for arm in PLAN["arms"]:
        stats = [x["rows"][arm]["stat"] for x in data]
        measures, units, _ = compute(stats, W)
        scores[arm] = measures
        d = pd.DataFrame([s["home"] for s in stats])
        rows.append(
            dict(
                arm=arm,
                homes=len(d),
                days=d.days.sum(),
                peak_c=d.peak_c.max(),
                low_c=d.low_c.min(),
                above_40_min=d.hot_minutes.sum(),
                above_40_occupied_min=d.hot_present.sum(),
                starts=d.starts.sum(),
                others=d.others.sum(),
                any_5=d.five_any.sum(),
                same_5=d.five_mode.sum(),
                similar_next=d.follow.sum(),
                again=d.again.sum(),
                full=d.full.sum(),
            )
        )
    contrast = []
    for name, unit in units.items():
        x, y = [scores[k][name] for k in PLAN["arms"]]
        contrast.append(dict(metric=name, unit=unit, **change(x, y)))
    return pd.DataFrame(contrast), pd.DataFrame(rows)


def meter_rows(observations):
    d = pd.DataFrame([dict(i=i, **s) for i, record in enumerate(observations) for s in record["meter"]])
    totals = d.drop(columns="i").groupby("mask", as_index=False).sum()
    rates = []
    for name, col, den in (
        ("unplugged", "unplugged", "minutes"),
        ("off_while_cooking", "unplug_cook", "cook_min"),
        ("matched_start", "matched", "cycles"),
        ("cook_minutes", "hit_cook", "cook_min"),
        ("warm_minutes", "hit_warm", "warm_min"),
        ("stale_on", "still_on", "off_min"),
        ("recent_on", "still_on_recent", "off_min"),
        ("unknown", "unknown", "minutes"),
    ):
        num = d.pivot(index="i", columns="mask", values=col)
        base = d.pivot(index="i", columns="mask", values=den)
        if num.isna().any().any() or not base.nunique(axis=1).eq(1).all():
            raise ValueError("incomplete masks")
        W = weights(len(num))
        est = ratio(100 * (W @ num.to_numpy(float)), (W @ base.habit.to_numpy(float))[:, None])
        each = {arm: est[:, i] for i, arm in enumerate(num.columns)}
        diff = each["habit"] - each["shifted"]
        lo, hi, n = intervals(diff)
        rates.append(
            dict(
                metric=name,
                denominator=den,
                **{k: x[0] for k, x in each.items()},
                habit_minus_shifted=diff[0],
                lo=lo,
                hi=hi,
                draws=n,
            )
        )
    return totals, pd.DataFrame(rates)


def simultaneous(data):
    df = pd.DataFrame([s for record in data for s in record["motion"]])
    rows = []
    for method, sub in df.groupby("method"):
        pct = sub.over_three * 100 / sub.minutes
        row = sub.drop(columns="method").sum().to_dict()
        rows.append(
            dict(
                method=method,
                **row,
                pct=100 * row["over_three"] / row["minutes"],
                p10=pct.quantile(0.1),
                median=pct.median(),
                p90=pct.quantile(0.9),
                max_pct=pct.max(),
                zero_homes=pct.eq(0).sum(),
            )
        )
    return pd.DataFrame(rows)


def aggregate(records, panel):
    by_arm = [(k, r) for d in records for k, r in d["rows"].items()]
    weekly = pd.DataFrame([w for k, r in by_arm for w in r["weeks"]])
    support = weekly.groupby(["panel", "size"], as_index=False).home.nunique()
    insufficient = [
        name
        for name in ("oct19", "oct19_present", "year")
        if set(support[support.panel == name]["size"]) != {1, 2, 3}
    ]
    if insufficient:
        if panel != "practice":
            raise ValueError("missing audit strata")
        print("practice only, unavailable size-adjusted subgroups", insufficient)
        weekly = weekly[~weekly.panel.isin(insufficient)]
    raw = comparison(weekly)
    diff = diary_delta(weekly)
    annual = pd.DataFrame([dict(arm=k, **r["annual"]) for k, r in by_arm])
    tied = annual.groupby("arm", as_index=False).sum()
    total, rates = meter_rows(records)
    ae, bounds = effects(records)
    return dict(
        sample=support,
        diary=raw,
        changes=diff,
        annual=tied,
        meter=total,
        missing=rates,
        aircon=ae,
        bounds=bounds,
        motion=simultaneous(records),
    )


def scripts():
    return files(("jointreport", "followup"))


def run(panel):
    m, records = collect(panel)
    base = EVIDENCE if panel == "audit" else BASE / "practice_results"
    meta = {}
    for key, df in aggregate(records, panel).items():
        path = base / ("integrated_" + key + ".csv")
        csv(path, df)
        meta[path.name] = checksum(path)
        if key in ("bounds", "annual", "missing", "motion"):
            print(df.round(5).to_string(index=False))
        if key == "changes":
            print(df[df.panel == "oct19_present"].round(3).to_string(index=False))
    save(base / "integrated.json", dict(summary=m, source=scripts(), tables=meta))
    verify(panel)


def verify(panel="audit"):
    base = EVIDENCE if panel == "audit" else BASE / "practice_results"
    receipt = read(base / "integrated.json")
    m = receipt["summary"]
    if (
        read(FROZEN) != identity()
        or signature(identity()) != m["tag"]
        or m["homes"] != len(cases(panel))
        or receipt["source"] != scripts()
        or any(checksum(base / k) != v for k, v in receipt["tables"].items())
    ):
        raise ValueError("sources or digests")

    if panel == "audit":
        before = read(EVIDENCE / "incomplete.json")
        ok = m["unchanged"]
        if (
            before["finished_homes"] != ok["homes"]
            or before["packets"] != ok["packets"]
            or before["payload_digest"] != ok["checksum"]
            or m["packets"] <= ok["packets"]
        ):
            raise ValueError("reproduction")

    def get(name):
        return pd.read_csv(base / ("integrated_" + name + ".csv"))

    d = get("diary")
    delta = get("changes")
    keys = ["panel", "metric", "denominator"]
    for arm in PLAN["arms"]:
        z = delta.merge(d[d.arm == arm], on=keys, how="left", validate="1:1")
        if not np.allclose(z.adjusted, z[arm]) or not np.allclose(
            z.household - z.shared, z.delta, atol=1e-7
        ):
            raise ValueError("standardization")
    yearly = get("annual").set_index("arm")
    if (
        not yearly[["meal_min", "days", "multi_days", "shared_days", "shower_visits"]]
        .nunique()
        .eq(1)
        .all()
    ):
        raise ValueError("different attendance")
    if panel == "audit":
        cases_checked = pd.read_csv(EVIDENCE / "handovers.csv").set_index("panel")
        if not yearly.shower_visits.eq(cases_checked.at["audit", "visits"]).all():
            raise ValueError("handover reconciliation")
    if yearly.loc["household", "rice_without_operator"] or yearly.loc["household", "fridge_alone"]:
        raise ValueError("physical use")
    raw = get("meter").set_index("mask")
    if not (
        (raw.matched + raw.other + raw.duplicates).equals(raw.starts)
        and raw.loc["habit", "unplugged"] == raw.loc["shifted", "unplugged"]
        and raw.cycles.nunique() == 1
    ):
        raise ValueError("meter reconciliation")
    for t in get("missing").itertuples():
        if not np.isclose(t.habit - t.shifted, t.habit_minus_shifted, atol=1e-7):
            raise ValueError("loss delta")
    print("verified", panel, m, signature(receipt["tables"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "practice", "verify"))
    args = parser.parse_args()
    if args.action == "verify":
        verify()
    else:
        run(args.action)
