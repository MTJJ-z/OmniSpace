"""Sensor contract shared by producers, the point-in-time reader and replay."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Channel:
    unit: str
    scale: int = 1
    every: int = 1
    noise: float = 0
    # Changing state channels can be observed on every tick. A sparse sensor has its own cadence.
    source: str = "telemetry"

    def __post_init__(self):
        if self.every < 1 or self.scale < 1 or self.noise < 0:
            raise ValueError("invalid cadence or resolution")


class Signals:
    def __init__(self, n):
        self.n = n
        self.spec: dict[str, Channel] = {}
        self.values: dict[str, np.ndarray] = {}

    def put(self, name, values, unit="bool", scale=1, every=1, noise=0, source="telemetry"):
        if name in self.spec or name.count(".") != 2:
            raise ValueError(f"invalid or duplicate channel {name}")
        data = np.asarray(values)
        if data.ndim == 0:
            data = np.full(self.n, values)
        if data.shape != (self.n,):
            raise ValueError(f"wrong shape {name}")
        self.spec[name] = Channel(unit, scale, every, noise, source)
        self.values[name] = data.astype("f4", copy=False) if data.dtype.kind == "f" else data
        return values

    def __getitem__(self, name):
        return self.values[name]
