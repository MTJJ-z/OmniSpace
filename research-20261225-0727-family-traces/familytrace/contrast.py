"""Household-level resampling. The same home indices enter each side of every paired contrast."""

import numpy as np
import pandas as pd
from realism.hourly import REFERENCE

from . import HOUSEHOLD, PROTOCOL

PANELS = ("prior", "paired", "replication")


def weights(n):
    cfg = PROTOCOL["paired_bootstrap"]
    u = np.random.default_rng(cfg["seed"]).integers(n, size=(cfg["draws"], n))
    return np.vstack([np.ones(n), *(np.bincount(row, minlength=n) for row in u)])


def ratio(a, b):
    return np.divide(a, b, out=np.full(np.shape(a), np.nan, dtype=float), where=b > 0)


def metric_table(x):
    x = x.copy()
    x["runtime_le_2.53_days"] = x.ac_hours <= 24 * 2.53
    x["runtime_ge_105.19_days"] = x.ac_hours >= 24 * 105.19
    x["sjl_negative"] = (x.sjl < 0).where(x.sjl.notna())
    x["sjl_over_60"] = (x.sjl > 60).where(x.sjl.notna())
    x["hot_home"] = x.hot_minutes.gt(0)
    x["hot_occupied_home"] = x.hot_present.gt(0)
    x["several_in_multi"] = x.several_showers.where(x.members > 1, 0)
    x["multi_nights"] = x.nights.where(x.members > 1, 0)
    x["several_alone"] = x.several_showers.where(x.members.eq(1), 0)
    x["single_nights"] = x.nights.where(x.members.eq(1), 0)
    x["all_starts"] = x.starts + x.others
    x["resident_midnights"] = x.members * x.nights
    x["silent_events_1000h"] = x.room_silent_60 * 60000
    specs = []

    def add(key, unit, top=None, bottom=None):
        specs.append((key, unit, top or key, bottom))

    for key in (
        "runtime_le_2.53_days",
        "runtime_ge_105.19_days",
        "sjl_negative",
        "sjl_over_60",
        "hot_home",
        "hot_occupied_home",
        "five_any",
        "five_first",
        "five_mode",
        "follow",
        "trio",
    ):
        add(key, "%")
    for key, unit in [
        ("winter_c", "C"),
        ("peak_c", "C"),
        ("low_c", "C"),
        ("ac_hours", "h/home/y"),
        ("phase_strength", "0-1"),
        ("quiet_longest", "min"),
        ("installed", "channels/home"),
        ("packets", "reports/home/y"),
        ("net_kwh", "kWh/home/y"),
        ("hot_present", "min/home/y"),
        ("shower_time", "min/home/y"),
        ("closed_unlocked_minutes", "min/home/y"),
    ]:
        add(key, unit)
    add("winter_heat_h", "h/day", "heat_h")
    for key in ("work_sleep", "free_sleep", "work_wake", "free_wake"):
        add(key, "min vs 00h")
    for key in (
        "washes",
        "shower_cycles",
        "fridge_starts",
        "empty_light_30",
        "starts",
        "others",
        "rings",
        "pickups",
        "constant_door",
        "chain",
        "reported_chain",
        "matched_chain",
        "waits",
        "cross_tv",
        "room_silent_60",
        "entry_days",
        "scorable",
        "hits",
        "zeros",
        "days_started",
    ):
        add(key, "events/home/y")
    for key, top, bottom in [
        ("several_showers", "several_showers", "nights"),
        ("several_in_multi", "several_in_multi", "multi_nights"),
        ("several_alone", "several_alone", "single_nights"),
        ("shower_heat", "shower_tail", "shower_cycles"),
        ("flat_wash", "flat", "washes"),
        ("wash_half", "wash_half", "washes"),
        ("wash_one", "wash_one", "washes"),
        ("living_silent", "room_silent_minutes", "living_minutes"),
        ("empty_rises", "empty_rises", "motion_rises"),
        ("active_shared", "motion_shared", "sharing"),
        ("pir_when_moving", "pir_shared", "moving_shared"),
        ("reported_when_moving", "reported_shared", "moving_shared"),
        ("reported_if_installed", "reported_shared", "moving_w_sensor"),
        ("same_task_midnight", "same_task_midnights", "resident_midnights"),
        ("actor_not_primary", "others", "all_starts"),
        ("asleep_starts", "asleep_starts", "starts"),
        ("hit_scorable", "hits", "scorable"),
        ("other_that_day", "zeros_other", "zeros"),
        ("late_that_day", "zeros_late", "zeros"),
        ("again", "again", "follow"),
        ("full", "full", "follow"),
        ("chain_at_ring", "chain_paired", "controls"),
        ("chain_shift", "chain_shifts", "controls"),
        ("no_heads_changed", "chain_stable", "chain"),
        ("bell_at_poll", "coarse_bell", "rings"),
        ("chain_at_installed", "visible_chain", "chain"),
        ("matched_all", "matched_chain", "chain"),
        ("matched_installed", "matched_chain", "visible_chain"),
        ("matched_reports", "matched_chain", "reported_chain"),
    ]:
        add(key, "%", top, bottom)
    for key, unit, top, bottom in [
        ("shower_litres", "L/cycle", "shower_volume", "shower_cycles"),
        ("shower_minutes", "min/cycle", "shower_time", "shower_cycles"),
        ("delay", "min/delay", "wait_total", "waits"),
        ("wash_energy", "kWh/cycle", "wash_kwh", "washes"),
        ("wash_water", "L/cycle", "wash_l", "washes"),
        ("wash_duration", "min/cycle", "wash_minutes", "washes"),
        ("silent_events_1000h", "/1000h", "silent_events_1000h", "living_minutes"),
    ]:
        add(key, unit, top, bottom)
    return x, specs


def intervals(x):
    finite = x[1:][np.isfinite(x[1:])]
    if not np.isfinite(x[0]) or not len(finite):
        return np.nan, np.nan, len(finite)
    lo, hi = np.quantile(finite, [0.025, 0.975])
    return lo, hi, len(finite)


def references():
    old = pd.read_csv(HOUSEHOLD / "evidence" / "benchmarks.csv").set_index("metric")
    refs = {
        k: (r.reference, r.source)
        for k, r in old.iterrows()
        if k
        in {
            "runtime_le_2.53_days",
            "runtime_ge_105.19_days",
            "sjl_negative",
            "sjl_over_60",
            "winter_c",
            "winter_heat_h",
            "cool_mae_days",
            "cool_mae_active",
            "heat_mae_days",
            "heat_mae_active",
        }
    }
    refs.update(washes=(284, "UK HES p273"), wash_half=(50, "UK HES p271"), wash_one=(90, "UK HES p271"))
    return refs


def hourly_values(frame, W, homes):
    rows = []
    measures = {}
    for season, ref in REFERENCE.items():
        data = frame[frame.season == season]

        def pool(column, data=data):
            cells = data.pivot(index="home", columns="hour", values=column).loc[homes, range(24)]
            if cells.isna().any().any():
                raise ValueError("incomplete hours")
            return W @ cells.to_numpy(float)

        minutes = pool("minutes")
        rates = {}
        for name, col in (("days", "days"), ("active", "active_days")):
            rates[name] = ratio(100 * minutes, 60 * pool(col))
            measures[season + "_mae_" + name] = np.abs(rates[name] - ref).mean(axis=1)
        for hour, value in enumerate(ref):
            rows.append(
                dict(
                    season=season,
                    hour=hour,
                    reference=value,
                    days=rates["days"][0, hour],
                    active=rates["active"][0, hour],
                    minutes=int(minutes[0, hour]),
                )
            )
    return measures, pd.DataFrame(rows)


def compare(homes, hours):
    groups = {k: homes[homes.panel == k].sort_values("home").reset_index(drop=True) for k in PANELS}
    for k in ("home", "members", "station", "days"):
        if not groups["prior"][k].equals(groups["paired"][k]):
            raise ValueError("unpaired " + k)
    ref = references()
    draws = {}
    total = []
    curves = []
    units = {}
    for panel, frame in groups.items():
        if not len(frame) or frame.home.duplicated().any():
            raise ValueError("empty or non-unique home panel")
        W = weights(len(frame))
        x, specs = metric_table(frame)
        draws[panel] = {}
        for key, unit, top, bottom in specs:
            units[key] = unit
            a = x[top].to_numpy(float)
            if np.isnan(a).all():
                continue
            b = x[bottom].to_numpy(float) if bottom else np.ones(len(x))
            good = np.isfinite(a) & np.isfinite(b)
            if np.any((b < 0) | ((b == 0) & (a != 0) & good)):
                raise ValueError((key, "invalid denominator"))
            y = W[:, good] @ a[good]
            z = W[:, good] @ b[good]
            draws[panel][key] = ratio(y, z) * (100 if unit == "%" else 1)
            total.append(
                dict(
                    panel=panel,
                    metric=key,
                    numerator=y[0],
                    denominator=z[0],
                    contributing_homes=int((good & (b > 0)).sum()),
                )
            )
        hm, profile = hourly_values(hours[hours.panel == panel], W, frame.home.tolist())
        for key in hm:
            units[key] = "pp"
        draws[panel].update(hm)
        curves.append(profile.assign(panel=panel))
    results = []
    for key, unit in units.items():
        row = dict(metric=key, unit=unit)
        for p in PANELS:
            if key in draws[p]:
                row[p] = draws[p][key][0]
        if key in draws["prior"]:
            diff = draws["paired"][key] - draws["prior"][key]
            row["delta"] = diff[0]
            row["lo"], row["hi"], row["valid_draws"] = intervals(diff)
        else:
            row["paired_lo"], row["paired_hi"], row["valid_draws"] = intervals(draws["paired"][key])
        if key in ref:
            anchor, source = ref[key]
            row.update(reference=anchor, source=source)
            error = np.abs(draws["paired"][key] - anchor) - np.abs(draws["prior"][key] - anchor)
            row["error_change"] = error[0]
            row["error_lo"], row["error_hi"], _ = intervals(error)
        results.append(row)
    return pd.DataFrame(results), pd.DataFrame(total), pd.concat(curves, ignore_index=True)


def delivery(channels, level):
    if level not in ("name", "link"):
        raise ValueError("device or transport")
    cols = [
        "attempts",
        "outage_lost",
        "radio_lost",
        "pending",
        "received",
        "buffered",
        "gaps",
        "long_gaps",
        "disconnects",
        "restores",
        "prompt",
        "latency_sum",
    ]
    g = channels.groupby(["panel", level], sort=True)
    x = g[cols].sum()
    x["homes"] = g.home.nunique()
    x["channels"] = g.size()
    x["median_worst_gap_min"] = g.max_gap.median() / 60
    x["p90_worst_gap_min"] = g.max_gap.quantile(0.9) / 60
    for label, top, bot in [
        ("outage_pct", "outage_lost", "attempts"),
        ("radio_pct", "radio_lost", "attempts"),
        ("long_gap_pct", "long_gaps", "gaps"),
        ("buffered_pct", "buffered", "received"),
        ("prompt_pct", "prompt", "restores"),
    ]:
        x[label] = 100 * x[top] / x[bot].replace(0, np.nan)
    x["latency_s"] = x.latency_sum / x.received.replace(0, np.nan)
    return x.reset_index()
