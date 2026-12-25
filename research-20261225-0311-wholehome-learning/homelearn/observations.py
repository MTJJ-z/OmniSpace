"""Time travel is opt-in for the offline labeler. Snapshot access always enforces both clocks."""

from dataclasses import dataclass
from functools import cached_property

import numpy as np
import pyarrow as pa

from homelearn.channels import Channel
from homelearn.contracts import DAY


@dataclass
class Timeline:
    schema: dict[str, Channel]
    table: pa.Table

    @classmethod
    def load(cls, public, columns=None):
        meta = public.describe()
        channels = {k: Channel(**v) for k, v in meta["channels"].items()}
        selected = (
            None if columns is None else ["tick", "received", *sorted(set(columns) & channels.keys())]
        )
        return cls(channels, public.samples(selected))

    def __post_init__(self):
        self.size = self.table.num_rows
        self.days = self.size // DAY
        self.values = {}
        tick = self.table["tick"].to_numpy()
        self.received = self.table["received"].to_numpy()
        if not np.array_equal(tick, np.arange(self.size)) or np.any(self.received < tick):
            raise ValueError("invalid packet order or receipt")
        if self.size % DAY:
            raise ValueError("expected complete days")

    def unpack(self, key):
        if key not in self.values:
            if key not in self.schema:
                self.values[key] = np.full(self.size, np.nan)
            else:
                values = self.table[key].cast(pa.float64()).to_numpy()
                self.values[key] = values / self.schema[key].scale
        return self.values[key]

    def snapshot(self, ticks):
        return AsOf(self, np.atleast_1d(ticks).astype(int))


@dataclass
class AsOf:
    data: Timeline
    times: np.ndarray

    def __post_init__(self):
        if self.times.ndim != 1 or np.any((self.times < 0) | (self.times >= self.data.size)):
            raise ValueError("invalid cutoff")

    def history(self, key, n):
        if n <= 0:
            raise ValueError("width must be positive")
        indices = self.times[:, None] - np.arange(n)
        available = (indices >= 0) & (self.data.received[indices.clip(0)] <= self.times[:, None])
        return np.where(available, self.data.unpack(key)[indices.clip(0)], np.nan)

    def latest(self, key, ttl=None, with_age=False):
        ch = self.data.schema.get(key)
        horizon = (ch.every * 2 if ch else 1) if ttl is None else ttl
        candidates = self.history(key, horizon + 1)
        age = np.isfinite(candidates).argmax(axis=1)
        values = candidates[np.arange(len(age)), age]
        if with_age:
            return values, np.where(np.isfinite(values), age, np.nan)
        return values

    def mean(self, key, n, min_fraction=0.5):
        window = self.history(key, n)
        expect = n / self.data.schema[key].every if key in self.data.schema else n
        count = np.isfinite(window).sum(axis=1)
        return np.divide(
            np.nansum(window, axis=1),
            count,
            out=np.full(len(window), np.nan),
            where=(count >= expect * min_fraction) & (count > 0),
        )

    @cached_property
    def temperature(self):
        a, age = self.latest("bedroom.air.temp", with_age=True)
        backup = self.latest("bedroom.thermometer.temp")
        # A single disagreeing pair is a reason to abstain, never permission to choose a favored sensor.
        conflict = np.abs(a - backup) > 2.6
        return np.where(conflict, np.nan, a), age, conflict
