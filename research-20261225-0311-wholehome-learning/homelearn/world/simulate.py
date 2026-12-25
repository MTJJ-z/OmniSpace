"""A causal household trajectory before any automated bedroom intervention."""

from dataclasses import dataclass

import numpy as np

from homelearn.channels import Signals
from homelearn.contracts import AC, DAY, STEP_MIN
from homelearn.runtime import Cohort
from homelearn.world.appliances import distributed_energy, routines
from homelearn.world.calendar import calendar, lagged, weather
from homelearn.world.house import Profile, sample_profile
from homelearn.world.plant import HORIZON, Response, operate
from homelearn.world.resident import Evening, evenings
from homelearn.world.rooms import envelope


@dataclass(slots=True)
class Trajectory:
    profile: Profile
    signals: Signals
    evenings: list[Evening]
    free: np.ndarray
    actual: list[Response]


def simulate(cohort: Cohort, index: int):
    days = cohort.days
    seed = cohort.seed_at(index)
    alternate = cohort.generator == "alternate"
    p = sample_profile(cohort.key(index), seed, days)
    c = calendar(p, seed, days, alternate)
    weather(c, p, seed, alternate)
    s = Signals(c.n)
    watts = routines(c, p, seed, s)
    watts += envelope(c, p, seed, s, alternate)
    net = distributed_energy(c, p, seed, s, watts)
    base_cost = np.cumsum(
        np.maximum(0, net.reshape(days, DAY)) * c["price"].reshape(days, DAY) * STEP_MIN / 60000, axis=1
    )
    s.put("home.meter.base_cost", base_cost.ravel(), "CNY", 100)
    cases = evenings(c, p, seed, s, alternate)
    ix = c.anchor[:, None] + np.arange(1, HORIZON + 1)
    temp = s["bedroom.air.temp"].copy()
    free = temp[ix]
    actual = [operate(e, row) for e, row in zip(cases, free, strict=True)]

    def draw(name, dtype="i2"):
        data = np.zeros(c.n, dtype=dtype)
        data[ix] = [getattr(a, name) for a in actual]
        return data

    mode = draw("modes")
    power = draw("power")
    target = draw("targets")
    s.put(AC + ".mode", mode, "mode")
    s.put(AC + ".on", mode > 0)
    s.put(AC + ".target", target, "°C")
    s.put(AC + ".watts", power, "W")
    s.put(AC + ".fan", (mode > 0).astype("i2") + (power // 530), "level")
    # Residual heat decays overnight. An explicit morning reset keeps evening replays independent.
    temp[ix] = [a.temperature for a in actual]
    tail = ix[:, -1, None] + np.arange(1, 49)
    keep = tail < c.n
    residual = temp[ix[:, -1]] - free[:, -1]
    decay = 0.918 ** np.arange(1, 49)
    temp[tail[keep]] += (residual[:, None] * decay)[keep]
    delta = temp - s["bedroom.air.temp"]
    s.values["bedroom.air.temp"] = temp
    s.put("bedroom.thermometer.temp", temp, "°C", 10, 2, 0.35)
    s.values["bedroom.air.rh"] = np.clip(s["bedroom.air.rh"] - np.abs(delta) * 0.82, 10, 99)
    s.values["bedroom.air.wall"] += lagged(delta, 0.968, 0)
    net += power
    s.put("home.meter.net", net, "W", 1, 1, 4)
    kwh = np.maximum(net, 0) * STEP_MIN / 60000
    s.put("home.meter.import", np.cumsum(kwh), "kWh", 1000)
    costs = np.cumsum(kwh * c["price"])
    s.put("home.meter.cost", costs, "CNY", 100)
    s.put(
        "home.meter.rolling30",
        costs - np.concatenate(([0.0] * min(30 * DAY, c.n), costs[: max(0, c.n - 30 * DAY)])),
        "CNY",
        100,
        6,
    )
    return Trajectory(p, s, cases, free, actual)
