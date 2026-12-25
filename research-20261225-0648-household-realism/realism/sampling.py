"""Keep the original clocks, schema and labeler. Only packets cross this boundary."""

from dataclasses import asdict

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
from homelearn.channels import Channel
from homelearn.contracts import AC, DAY
from homelearn.features.catalog import VOCABULARY
from homelearn.ingest import Acquisition, encode_sensor, event_table
from homelearn.labels import (
    LAST_SLOT,
    OBSERVE,
    SETTLE,
    START_SLOT,
    WATCH,
    observed,
    triggers,
)
from homelearn.observations import Timeline
from homelearn.prepare import build
from homelearn.world.house import stream

PRE = ("day", "tick", "eligibility", *VOCABULARY)
POST = (
    "start",
    "mode",
    "setpoint",
    "duration",
    "reach",
    "label_status",
    "reach_state",
    "start_ready",
    "end_ready",
)


class Packets:
    def __init__(self, acquisition: Acquisition):
        self.data = acquisition

    def describe(self):
        return {"channels": {key: asdict(ch) for key, ch in self.data.channels.items()}}

    def samples(self, columns):
        return self.data.samples.select(columns)

    def activity(self, device):
        return self.data.actions.filter(pc.equal(self.data.actions["object"], device))


def decisions(data: Acquisition):
    table = build(Packets(data))
    validate(table)
    return table


def validate(table):
    if set(table.column_names) != set(PRE + POST):
        raise ValueError("changed decision boundary")

    def col(name):
        return table[name].to_numpy()

    day, tick, start, mode, target = map(col, ("day", "tick", "start", "mode", "setpoint"))
    eligible = col("eligibility") == "eligible"
    live = tick != -1
    scored = np.isfinite(start)
    has_target = np.isfinite(target)
    if not (
        np.array_equal(day, np.arange(len(day)))
        and np.all(tick[live] // DAY == day[live])
        and np.all((tick[live] % DAY >= START_SLOT) & (tick[live] % DAY <= LAST_SLOT))
        and np.all(~eligible | live)
        and np.array_equal(eligible, np.isfinite(col("indoor")))
        and np.all(~scored | eligible)
        and np.isin(start[scored], [0, 1]).all()
        and np.array_equal(col("start_ready"), np.where(scored, tick + OBSERVE + SETTLE, -1))
        and np.array_equal(np.isfinite(mode), start == 1)
        and np.isin(mode[start == 1], [0, 1]).all()
        and np.all(~has_target | (start == 1))
        and np.isin(target[has_target], np.arange(16, 31)).all()
        and all(np.isnan(col(name)[~eligible]).all() for name in VOCABULARY)
    ):
        raise ValueError("invalid clock, exposure or label")


def ideal(world):
    """Perfect logs and noiseless scheduled WATCH sensors, for diagnosis only."""
    s = world.signals
    tick = np.arange(s.n)
    cols = {"tick": tick, "received": tick, "home.gateway.ac_log": np.ones(s.n, bool)}
    schema = {"home.gateway.ac_log": Channel("bool")}
    for name in sorted(WATCH - schema.keys()):
        ch = s.spec[name]
        schema[name] = ch
        cols[name] = encode_sensor(
            name, s[name], Channel(ch.unit, ch.scale, ch.every), tick % ch.every == 0, None
        )
    packets = pa.table(cols)
    data = Timeline(schema, packets)
    events = event_table(world.commands, packets.select(["tick"]), np.ones(s.n, bool), np.zeros(s.n))
    op = triggers(data)
    return pa.table(
        {
            "day": np.arange(data.days),
            "tick": op.ticks,
            "eligibility": op.reason,
            **observed(data, events, op),
        }
    )


def disconnect_mask(n, seed):
    """Uncalibrated appliance-link failure, from a few hours to several days."""
    rng = stream(seed, "disconnect")
    failed = np.zeros(n, dtype=bool)
    for t in rng.integers(0, n, rng.poisson(n / (DAY * 97))):
        failed[t : t + min(6 * DAY, 12 + rng.geometric(1 / DAY))] = True
    return failed


def disconnect(data, failed):
    # Preserve all other devices, clocks and health channels. Do not leave orphaned commands.
    table = data.samples
    for name in table.column_names:
        if name.startswith(AC + ".") or name == "home.gateway.ac_log":
            replaced = pc.if_else(failed, False if name == "home.gateway.ac_log" else None, table[name])
            table = table.set_column(table.schema.get_field_index(name), name, replaced)
    actions = data.actions
    drop = failed[actions["tick"].to_numpy()] & pc.equal(actions["object"], AC).to_numpy()
    return Acquisition(
        table,
        actions.filter(~drop),
        data.channels,
        {**data.quality, "extra_link_down_ticks": int(failed.sum())},
    )
