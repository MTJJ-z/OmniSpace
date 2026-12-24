"""Reconstruct as-of packets, without importing a simulator or seeing outcomes."""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

import numpy as np

from omni import room_channels as spec

COLUMNS = np.arange(spec.COUNT)
PERM = np.array([spec.mapping(i) for i in range(spec.ADDRESSES)], dtype=np.uint8)
AFFECTS = np.array([[i in spec.affected(s) for i in COLUMNS] for s in range(len(spec.SCENES))])
GROUPS = np.array(
    [[spec.current_layout(i, s) for i in range(spec.LAYOUTS)] for s in range(len(spec.SCENES))],
    dtype=np.uint8,
)
CENTER, SCALE = np.array([spec.SCALE[role] for role in spec.ROLES], np.float32).T
OFFSET = np.asarray(spec.OFFSETS)
NORM = np.eye(len(spec.STATUS), dtype=np.float32)


class Rows:
    def arrays(self):
        return {f.name: getattr(self, f.name) for f in fields(self)}

    def __len__(self):
        return len(next(iter(self.arrays().values())))

    def take(self, index):
        return type(self)(**{k: v[index] for k, v in self.arrays().items()})

    def check(self):
        n = len(self)
        for f in fields(self):
            array = getattr(self, f.name)
            if len(array) != n or array.dtype.hasobject:
                raise ValueError(f"{f.name} 长度或类型不对")


@dataclass(frozen=True)
class Reports(Rows):
    """One latest packet per logical source per checkpoint, before a registry edit.

    The observed value comes from the physical sample instant.
    Rebinding is an intervention on the observation path alone, not on the home.
    lag is total delay from physical observation to visibility. A late packet
    leaves no trace in the input, including its quality and sample age.
    """

    values: np.ndarray
    age: np.ndarray
    lag: np.ndarray
    quality: np.ndarray
    installation: np.ndarray
    layout: np.ndarray
    edit: np.ndarray

    def check(self):
        super().check()
        for key in ("values", "age", "lag", "quality"):
            a = getattr(self, key)
            if a.shape != (len(self), spec.COUNT, spec.FRAMES) or a.dtype != (
                "float32" if key == "values" else "uint8"
            ):
                raise ValueError(f"{key} 维度或类型不对")
        for key, limit in (
            ("installation", spec.ADDRESSES),
            ("layout", spec.LAYOUTS),
            ("edit", len(spec.SCENES)),
        ):
            a = getattr(self, key)
            if a.shape != (len(self),) or a.dtype != "uint8" or (a >= limit).any():
                raise ValueError(f"{key} 登记范围不对")
        if (self.quality >= spec.PRIOR).any():
            raise ValueError("原始来源不得标注推导的绑定状态")

    def condition(self, scene):
        if type(scene) is not int or not 0 <= scene < len(spec.SCENES):
            raise ValueError("无效的对照")
        return replace(self, edit=np.full_like(self.edit, scene))


@dataclass(frozen=True)
class View(Rows):
    """Only observable channels in resolved semantic order. No ID, split or label."""

    values: np.ndarray
    age: np.ndarray
    state: np.ndarray
    layout: np.ndarray

    def encode(self):
        v = (self.values - CENTER[None, :, None]) / SCALE[None, :, None]
        valid = self.state == spec.OK
        a = np.where(valid, self.age / np.float32(spec.TTL), np.float32(0))
        z = np.where(valid, np.clip(v, -4, 4), np.float32(0))
        return np.concatenate([z[..., None], a[..., None], NORM[self.state]], axis=-1).reshape(
            len(self), spec.COUNT, spec.INPUT
        )


def ordered(rows: Reports):
    """Materialise endpoint order during moves, including packets from old bindings."""
    # Each kit exchange is its own inverse. Old addresses are never input features.
    now = rows.installation ^ np.where(rows.edit == spec.MOVE, spec.POD, 0).astype("uint8")
    slots = PERM[now]
    initial = PERM[rows.installation]
    post = np.asarray(spec.OFFSETS) >= spec.CHANGE_AT
    positions = np.where(post, slots[..., None], initial[..., None])

    def scatter(v):
        return np.take_along_axis(v, positions, axis=1)

    packets = [scatter(a) for a in (rows.values, rows.age, rows.lag, rows.quality)]
    return now, packets


def resolve(rows: Reports, *, diagnostic_old_map=False):
    """Reconstruct only what was knowable. The stale-map counterexample is
    deliberately restricted to the offline paired audit.
    """
    rows.check()
    now, packets = ordered(rows)
    at = PERM[rows.installation if diagnostic_old_map else now]
    values, age, lag, state = (np.take_along_axis(v, at[..., None], axis=1) for v in packets)
    room = GROUPS[rows.edit, rows.layout]
    # All three clocks must pass. Occurrence <= receipt <= visibility by construction.
    invalid = ~np.isfinite(values)
    for j, role in enumerate(spec.ROLES):
        v = values[:, j]
        if role == "humidity":
            invalid[:, j] |= (v < 0) | (v > 100)
        elif role == "power":
            invalid[:, j] |= v < 0
        elif role == "late":
            invalid[:, j] |= (v < 0) | (v >= 24)
        elif role not in spec.UNITS:
            invalid[:, j] |= (v != 0) & (v != 1)
    state[(state == spec.OK) & invalid] = spec.INVALID
    state[(age > spec.TTL) & (state != spec.MISSING)] = spec.STALE
    state[lag > age] = spec.MISSING
    changed = AFFECTS[rows.edit, :, None]
    when = rows.edit[:, None, None]
    # Physically sampled before the new binding. No carry across a version,
    # regardless of when the message arrived.
    invalidated = (when == spec.REPLACE) | (when == spec.MOVE) | (when == spec.UNBOUND)
    old = (OFFSET - age.astype("int16")) < spec.CHANGE_AT
    state[changed & invalidated & old & (lag <= age)] = spec.PRIOR
    state[changed & invalidated & (OFFSET < spec.CHANGE_AT)] = spec.PRIOR
    state[changed & (when == spec.LOSS) & (OFFSET >= spec.CHANGE_AT)] = spec.OFFLINE
    state[changed & (when == spec.UNBOUND) & (OFFSET >= spec.CHANGE_AT)] = spec.INVALID
    valid = state == spec.OK
    return View(np.where(valid, values, np.float32(0)), np.where(valid, age, np.uint8(0)), state, room)


def mask(encoding: np.ndarray, typical: bool):
    """Always before temporal encoding. Mask values and all availability signals."""
    if not typical:
        return encoding
    out = encoding.copy()
    out[:, spec.MASKED, :] = 0
    return out
