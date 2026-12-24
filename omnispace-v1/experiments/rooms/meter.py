"""Power stress fixtures. Targets are never used to synthesise meter features."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from omni import room_channels as s

from .families import DRY_W, HEATING_W, Design, generate, stream

PROFILES = ("fixed", "mixed", "shifted")


@dataclass(frozen=True)
class Circuit:
    watts: np.ndarray
    dry: np.ndarray
    shared: np.ndarray


def circuits(seed, ids, profile):
    """Persistent per-household installation, entirely outside the network."""
    if profile not in PROFILES:
        raise ValueError("回路组合未知")
    if profile == "fixed":
        shape = (len(ids), 2)
        return Circuit(np.full(shape, HEATING_W), np.full(shape, DRY_W), np.zeros(shape, bool))
    source = np.array([np.random.default_rng([seed, 306, int(i)]).random((2, 3)) for i in ids])
    stress = profile == "shifted"
    nominal = (510, 670, 795, 1100) if stress else (760, 1150, 1640, 2220)
    drying = (480, 800, 1180, 1550) if stress else (195, 395, 695, 1050)
    watts = np.take(nominal, (4 * source[..., 0]).astype(int))
    dry = np.take(drying, (4 * source[..., 1]).astype(int))
    shared = source[..., 2] < (0.92 if stress else 0.36)
    return Circuit(watts, dry, shared)


def measure(reports, circuit, rng):
    # Only simultaneous physical states from the fixture, before transport.
    # Use the exact same power channel, unit and clocks in all treatments.
    values = reports.values.copy()
    for room in (0, 1):
        start = room * s.WIDTH

        def raw(k, start=start):
            return values[:, start + s.BATH.index(k)]

        w = raw("power")
        # Non-heating loads and standby noise are already present.
        w += raw("heating") * (circuit.watts[:, room, None] - HEATING_W)
        w += raw("drying") * (circuit.dry[:, room, None] - DRY_W)
        # A shared socket on this circuit can operate without this heater.
        shared = circuit.shared[:, room, None]
        load = rng.uniform(480, 1950, (len(w), 1))
        active = rng.random(w.shape) < (0.075 + 0.245 * raw("light"))
        w += shared * active * load
    return replace(reports, values=values)


def panel(seed: int, design: Design, part: str, profile="mixed"):
    raw, y = generate(seed, design, part)
    # Use only fixture indices, not labels or future sensors. The equipment is
    # constant within a home and carried across years in the time holdout.
    homes = np.repeat(design.cohort(part), len(design.days(part)))
    unique, idx = np.unique(homes, return_inverse=True)
    fixture = circuits(seed, unique, profile)
    expanded = Circuit(fixture.watts[idx], fixture.dry[idx], fixture.shared[idx])
    reports = raw if profile == "fixed" else measure(raw, expanded, stream(seed, part, 39))
    return reports, y, expanded.shared[:, 0].copy()
