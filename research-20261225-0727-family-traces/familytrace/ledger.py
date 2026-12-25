"""Read the locked cohort in fixed order and reconcile independent day, channel and event counts."""

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from homelearn.runtime import digest, read, signature

from .cohort import cases
from .layout import DAY
from .run import LOCK, PRIVATE, identity, location


def validate_days(case, summary):
    table = pq.read_table(location(case)[0] / "days.parquet", use_threads=False).to_pandas()
    if not np.array_equal(table.day, np.arange(case.days)):
        raise ValueError("day ordering")
    status = np.select(
        [table["first"] < 0, table.scorable & table.hit, table.scorable], [0, 4, 3], default=-1
    )
    unseen = (status < 0) & table.status.isin([1, 2])
    if not ((table.status == status) | unseen).all() or (table.hit & ~table.scorable).any():
        raise ValueError("event clock")
    daily = table["first"] % DAY
    if not daily[table["first"] >= 0].between(990, 1240).all():
        raise ValueError("evening window")
    if not (table["first"][table["first"] >= 0] // DAY == table.day[table["first"] >= 0]).all():
        raise ValueError("entry on wrong date")
    mask = table.starts.gt(0)
    runs = table["mode"].where(table.hit, 0)
    group = runs.ne(runs.shift()).cumsum()
    long = table.hit.groupby(group).cumsum() >= 5
    check = dict(
        days=len(table),
        starts=table.starts.sum(),
        hits=table.hit.sum(),
        zeros=(table.scorable & ~table.hit).sum(),
        entry_days=table["first"].ge(0).sum(),
        scorable=table.scorable.sum(),
        zeros_late=table.late.sum(),
        days_started=mask.sum(),
        five_any=mask.rolling(5).sum().eq(5).any(),
        five_first=table.hit.rolling(5).sum().eq(5).any(),
        five_mode=long.any(),
        follow=False,
        again=False,
        full=False,
    )
    if long.any():
        at = long.idxmax()
        future = table.iloc[at + 1 : at + 31]
        near = (
            future.scorable
            & (future.temp - table.temp[at]).abs().le(2)
            & (future["first"] % DAY - daily[at]).abs().le(90)
        )
        if near.any():
            other = near.idxmax()
            check.update(
                follow=True,
                again=table.hit[other],
                full=(
                    runs[other] == runs[at]
                    and abs(table.target[other] - table.target.iloc[at - 4 : at + 1].median()) <= 1
                ),
            )
    for key, val in check.items():
        if val != summary[key]:
            raise ValueError((case.key, key, val, summary[key]))


def validate_summary(summary, channels):
    x = summary
    if not (
        len(channels) == x["installed"]
        and len({c["name"] for c in channels}) == len(channels)
        and sum(c["received"] for c in channels) == x["packets"]
        and x["matched_chain"] <= x["visible_chain"] <= x["chain"] <= x["rings"]
        and x["visible_chain"] == x["trio"] * x["chain"]
        and x["matched_chain"] <= x["reported_chain"]
        and x["chain_stable"] <= x["chain"]
        and x["chain_paired"] <= x["controls"] <= x["rings"]
        and x["chain_shifts"] <= x["controls"]
        and x["reported_shared"] <= x["moving_w_sensor"] <= x["moving_shared"]
        and x["full"] <= x["again"] <= x["follow"] <= x["five_mode"] <= x["five_first"] <= x["five_any"]
        and x["hot_present"] <= x["hot_minutes"]
        and not x["asleep_starts"]
        and 0 <= x["several_showers"] <= x["shower_nights"] <= x["nights"]
    ):
        raise ValueError(("event reconciliation", x["home"]))
    for c in channels:
        if not (
            c["attempts"] == sum(c[k] for k in ("received", "outage_lost", "radio_lost", "pending"))
            and c["buffered"] <= c["received"]
            and c["prompt"] <= c["restores"] <= c["disconnects"]
            and c["long_gaps"] <= c["gaps"] == max(0, c["received"] - 1)
        ):
            raise ValueError(("packet reconciliation", x["home"], c["name"]))


def ledger(group):
    if group not in {"paired", "replication"} or identity() != read(LOCK):
        raise ValueError("unexpected version or panel")
    batch = signature(read(LOCK))
    manifest = read(PRIVATE / group / "complete.json")
    ordered = cases(group)
    if manifest["identity"] != batch or set(manifest["households"]) != {c.key for c in ordered}:
        raise ValueError("panel manifest")
    homes = []
    channels = []
    hours = []
    for case in ordered:
        folder, _ = location(case)
        path = folder / "result.json"
        if digest(path) != manifest["households"][case.key]:
            raise ValueError(("summary changed", case.key))
        result = read(path)
        if (
            result["home"] != case.key
            or result["identity"] != batch
            or result["days"] != digest(folder / "days.parquet")
        ):
            raise ValueError("stale summary")
        summaries = result["summaries"]
        expected = {"prior", "new"} if group == "paired" else {"new"}
        if set(summaries) != expected or len(result["hourly"]) != len(expected) * 48:
            raise ValueError("unexpected world")
        validate_summary(summaries["new"], result["devices"])
        validate_days(case, summaries["new"])
        for label, row in summaries.items():
            if (
                row["home"] != case.key
                or row["days"] != case.days
                or row["step"] != (10 if label == "prior" else 1)
            ):
                raise ValueError("bad pairing")
            homes.append(dict(panel=label if label == "prior" else group, **row))
        for r in result["hourly"]:
            if r["version"] not in expected or not (
                0 <= r["minutes"] <= r["active_days"] * 60 <= r["days"] * 60
            ):
                raise ValueError("hourly denominator")
            hours.append(dict(home=case.key, panel="prior" if r["version"] == "prior" else group, **r))
        channels.extend(dict(home=case.key, panel=group, **c) for c in result["devices"])
    device = pd.DataFrame(channels)
    if device.received.sum() != manifest["packets"]:
        raise ValueError("number of packets")
    receipt = dict(
        households=len(ordered),
        days=sum(c.days for c in ordered),
        packets=manifest["packets"],
        result_set=signature(manifest["households"]),
        environment=manifest["environment"],
    )
    return pd.DataFrame(homes), pd.DataFrame(hours), device, receipt
