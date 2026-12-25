"""Sensor packet acquisition, noisy observations and sparse device activity."""

from dataclasses import dataclass

import numpy as np
import pyarrow as pa

from homelearn.channels import Channel, Signals
from homelearn.contracts import AC, Event
from homelearn.runtime import seed_for


@dataclass
class Acquisition:
    samples: pa.Table
    actions: pa.Table
    channels: dict[str, Channel]
    quality: dict


def burst(n, rng, rate, limit):
    result = np.zeros(n, dtype=bool)
    starts = rng.choice(n, rng.poisson(n * rate), replace=False)
    for i in starts:
        result[i : i + rng.integers(1, limit + 1)] = True
    return result


def encode_sensor(name, values, ch, keep, rng):
    # Resolution, range and nulls survive Parquet round trips. Non-read ticks stay null.
    if ch.unit == "bool":
        return pa.array(values.astype(bool, copy=False), mask=~keep, type=pa.bool_())
    if ch.noise:
        values = values + rng.normal(0, ch.noise, len(values)).astype("f4")
        if ch.unit not in ("°C", "W"):
            values = values.clip(0, 100 if ch.unit == "%" else None)
        elif ch.unit == "W" and name != "home.meter.net":
            values = values.clip(0)
    if ch.scale > 1 or values.dtype.kind == "f":
        values = np.rint(values * ch.scale)
    wide = name in ("home.water.total", "home.meter.import", "home.meter.cost", "home.meter.rolling30")
    dtype = np.int32 if wide else np.int16
    info = np.iinfo(dtype)
    if np.min(values) < info.min or np.max(values) > info.max or not np.isfinite(values).all():
        raise OverflowError(f"{name} out of range or nonfinite")
    return pa.array(values.astype(dtype), mask=~keep)


# Only commands emitted by a person are assigned an actor. Device edges capture state, not intent.
EDGES = (
    "on",
    "locked",
    "open",
    "alarm",
    "wet",
    "flush",
    "ring",
    "charge",
    "moving",
    "occupied",
    "approach",
)


def event_table(commands: list[Event], packets: pa.Table, online, latency):
    rows = []
    for e in commands:
        if online[e.tick]:
            rows.append(
                (
                    e.tick,
                    max(e.received, e.tick + int(latency[e.tick])),
                    e.object_id,
                    e.attribute,
                    str(e.value),
                    str(e.source),
                    e.member,
                )
            )
    schema = pa.schema(
        [
            ("tick", pa.int32()),
            ("received", pa.int32()),
            ("object", pa.string()),
            ("attribute", pa.string()),
            ("value", pa.string()),
            ("source", pa.string()),
            ("member", pa.string()),
        ]
    )
    parts = [pa.table({k: [row[i] for row in rows] for i, k in enumerate(schema.names)}, schema=schema)]
    for key in packets.column_names:
        device, _, attr = key.rpartition(".")
        if not device or device == AC or attr not in EDGES:
            continue
        values = packets[key].combine_chunks()
        valid = values.is_valid().to_numpy(zero_copy_only=False)
        array = (
            values.to_numpy(zero_copy_only=False)
            if not pa.types.is_boolean(values.type)
            else (values.fill_null(False).to_numpy(zero_copy_only=False))
        )
        ix = 1 + np.flatnonzero((array[1:] != array[:-1]) & valid[1:] & valid[:-1])
        if ix.size:
            items = [
                ix,
                ix + latency[ix],
                [device] * len(ix),
                [attr] * len(ix),
                np.where(array[ix] != 0, "1", "0"),
                ["device"] * len(ix),
                [None] * len(ix),
            ]
            parts.append(pa.table(dict(zip(schema.names, items, strict=True)), schema=schema))
    return pa.concat_tables(parts).sort_by(
        [("received", "ascending"), ("tick", "ascending"), ("object", "ascending")]
    )


def acquire(signals: Signals, commands: list[Event], seed: int, *, stress: bool = False):
    from numpy.random import default_rng

    n = signals.n
    rng = default_rng(seed_for(seed, "network"))
    tick = np.arange(n, dtype="i4")
    offline = burst(n, rng, 0.0016 if stress else 0.00065, 29)
    fault = burst(n, rng, 0.002 if stress else 0.0008, 17)
    conflict = burst(n, rng, 0.004 if stress else 0.0011, 9)
    drift = np.zeros(n, dtype="f4")
    if rng.random() < 0.54:
        at = int(rng.uniform(0.3, 0.88) * n)
        drift[at:] = np.linspace(0, rng.choice([-1.9, 2.2]), n - at)
    lag = np.where(rng.random(n) < (0.13 if stress else 0.046), rng.integers(1, 5, n), 0)
    log_ok = ~(fault | offline)
    health = {"home.gateway.online": ~offline, "home.gateway.ac_log": log_ok}
    columns = {"tick": pa.array(tick), "received": pa.array((tick + lag).astype("i4"))}
    columns.update({k: pa.array(v) for k, v in health.items()})
    schema = {k: Channel("bool", source="health") for k in health}
    schema.update(signals.spec)
    scheduled = lost = 0
    cadences = {every: tick % every == 0 for every in {ch.every for ch in schema.values()}}
    for name, ch in signals.spec.items():
        sensor_rng = default_rng(seed_for(seed, "sensor", name))
        scheduled_read = cadences[ch.every]
        if ch.source in ("calendar", "profile"):
            keep = scheduled_read
        else:
            keep = (
                scheduled_read
                & (~offline)
                & (sensor_rng.random(n, dtype="f4") > (0.045 if stress else 0.011))
            )
            if name.startswith(AC + "."):
                keep &= ~fault
        values = signals[name]
        if name == "bedroom.air.temp":
            values = values + drift
        elif name == "bedroom.thermometer.temp":
            values = values + 4.2 * conflict
        scheduled += int(scheduled_read.sum())
        lost += int(scheduled_read.sum() - keep.sum())
        columns[name] = encode_sensor(name, values, ch, keep, sensor_rng)
    samples = pa.table(columns)
    actions = event_table(commands, samples, log_ok, lag)
    return Acquisition(
        samples,
        actions,
        schema,
        {
            "scheduled": scheduled,
            "lost": lost,
            "offline_ticks": int(offline.sum()),
            "delayed_ticks": int((lag > 0).sum()),
            "ac_fault_ticks": int(fault.sum()),
            "disagreement_injected_ticks": int(conflict.sum()),
            "drift_end": float(drift[-1]),
        },
    )
