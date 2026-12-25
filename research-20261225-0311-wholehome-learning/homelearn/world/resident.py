"""Hidden behavior generator. Random innovations are pre-drawn, independent of policy actions."""

from dataclasses import dataclass

import numpy as np
from scipy.special import expit

from homelearn.channels import Signals
from homelearn.contracts import OFF, Action, Mode
from homelearn.world.calendar import Context, lagged
from homelearn.world.house import Profile, stream


@dataclass(frozen=True, slots=True)
class Evening:
    day: int
    tick: int
    present: bool
    wish: Action
    duration: int  # ticks of use
    correct: float
    adoption: float
    quit: float
    breakpoint: bool
    consent: float
    tolerance: float
    # These are never features. They support replay against a fixed stream of potential outcomes.
    activation: float
    preferred: float
    burden: float


def evenings(c: Context, p: Profile, seed: int, s: Signals, alternate: bool) -> list[Evening]:
    rng = stream(seed, "resident")
    t = c.anchor
    n = len(t)
    idx = np.arange(n)
    present = c["p1"][t] == 1
    room = s["bedroom.air.temp"][t]
    outdoor = c["temp"][t]
    rh = s["bedroom.air.rh"][t]
    active = c["exercise"][t]
    visitor = c["guests"][t] > 0
    habit = lagged(rng.normal(0, 0.95, n), 0.65, 0)
    # Recent home consumption before each decision. The AC is deliberately not included in base load.
    expense = s["home.meter.base_cost"][t]
    burden = p.economy * (0.58 * c["price"][t] + 0.42 * np.clip(expense * 30 / p.budget, 0.1, 2))
    shifted = (p.change >= 0) & (idx >= p.change)
    base_heat = p.heating + shifted * p.shift
    base_cool = p.cooling + shifted * p.shift
    if alternate:
        # Preference depends on running thermal acclimatization and past weather, with a soft dead band.
        previous = lagged(outdoor, 0.82, outdoor[0])
        apparent = (
            0.61 * room
            + 0.23 * s["bedroom.air.wall"][t]
            + 0.16 * previous
            + 0.041 * (rh - 50)
            + 1.35 * active
        )
        center = 22.4 + 0.16 * (previous - 18) + shifted * p.shift * 0.76 + habit
        delta = apparent - center
        cooling = delta >= 0
        strain = np.abs(delta) - 1.7 - 2.05 * burden + visitor * 0.35
        probability = 0.025 + 0.94 * expit(1.1 * strain)
        desired = (
            0.5 * center
            + 0.5 * np.where(cooling, base_cool, base_heat)
            + np.where(cooling, 1, -1) * (1.65 * burden - 0.6 * visitor - 0.45 * np.tanh(strain))
            - 0.7 * active
        )
    else:
        apparent = (
            room + 0.105 * (outdoor - 18) + 0.036 * (rh - 55) + 1.15 * active + 0.55 * visitor + habit
        )
        heat_need = base_heat - 1.0 - apparent
        cool_need = apparent - base_cool - 0.47
        cooling = cool_need > heat_need
        strain = np.maximum(heat_need, cool_need) - 2.2 * burden
        probability = 0.012 + 0.97 * expit(strain / (0.53 + p.noise * 0.62))
        delta = room - np.where(cooling, 27, 18)
        offset = {
            "constant": np.zeros(n),
            "linear": -0.29 * delta - 0.047 * (rh - 55) + 0.08 * (outdoor - 18),
            "threshold": np.where(room > 29, -2, np.where(room < 16, 2, 0)) + 0.8 * visitor,
            "periodic": 1.35 * np.cos(2 * np.pi * c["weekday"][t] / 7) + 0.7 * c["season"][t],
            "interaction": np.where(cooling, 1, -1) * (1.4 * burden - 1.9 * visitor)
            - 1.3 * active
            + 0.065 * delta,
            "nonlinear": -1.65 * np.tanh(delta / 3.3) + np.sin((rh - 50) / 7) + 0.9 * (c.slot[t] >= 116),
        }[p.trait]
        desired = np.where(cooling, base_cool, base_heat) + offset
    on = (rng.random(n) < probability) & present
    target = np.clip(np.rint(desired + rng.normal(0, p.noise, n)), 16, 30).astype(int)
    # Avoid commanding extra heat on an already hot night, or vice versa.
    target = np.where(cooling, np.minimum(target, np.floor(room)), np.maximum(target, np.ceil(room)))
    target = target.clip(16, 30).astype(int)
    length = np.clip(
        np.rint(
            8.5
            + np.abs(room - target) * 0.78
            - 2 * burden
            + visitor * 1.8
            - 1.1 * c["workday"][t]
            + rng.normal(0, 1.65 + p.noise, n)
        ),
        3,
        17,
    ).astype(int)
    adoption, quit_draw, correct = rng.random((3, n))
    consent = np.maximum(0.035, p.consent - 0.43 * ((p.fickle >= 0) & (idx >= p.fickle)))
    result = []
    for i in range(n):
        wish = Action(Mode.COOL if cooling[i] else Mode.HEAT, int(target[i])) if on[i] else OFF
        result.append(
            Evening(
                i,
                int(t[i]),
                bool(present[i]),
                wish,
                int(length[i]) if on[i] else 0,
                float(correct[i]),
                float(adoption[i]),
                float(quit_draw[i]),
                p.fickle == i,
                float(consent[i]),
                float(1.0 + p.noise),
                float(probability[i]),
                float(desired[i]),
                float(burden[i]),
            )
        )
    return result
