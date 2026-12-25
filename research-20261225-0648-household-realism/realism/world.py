"""A continuous natural trajectory, with no automation, approvals or reward model."""

from dataclasses import dataclass
from math import ceil, exp, floor

import numpy as np
from homelearn.channels import Signals
from homelearn.contracts import AC, DAY, STEP_MIN, Event, Mode, Origin
from homelearn.runtime import Cohort
from homelearn.world.appliances import distributed_energy, routines
from homelearn.world.calendar import Context, calendar, lagged
from homelearn.world.house import Profile, sample_profile, stream
from homelearn.world.rooms import envelope
from homelearn.world.simulate import simulate

from .activities import itinerary
from .climate import climate, thermal_mass


@dataclass
class World:
    signals: Signals
    commands: list[Event]
    latent: dict


def sigmoid(x):
    return 1 / (1 + exp(-x))


def intentions(c: Context, seed: int):
    """Proposals at room transitions and sleep, including starts outside the task window."""
    rng = stream(seed, "intents")
    bedroom = c["p1"] == 1
    entering = bedroom & ~np.r_[False, bedroom[:-1]]
    night = c["sleep"] & ((c.slot >= 116) | (c.slot < 24))
    lights_out = night & ~np.r_[False, night[:-1]]
    other = c.rooms["bedroom"] > bedroom.astype(int)
    others_enter = other & ~np.r_[False, other[:-1]]
    # A second resident may start the AC before P1. Cap queries to one per other-person visit.
    sources = [
        (np.flatnonzero(entering & (c.slot >= 70)), "P1", "entry"),
        (np.flatnonzero(lights_out), "P1", "sleep"),
        (np.flatnonzero(others_enter & (c.slot >= 80)), "P2", "other"),
    ]
    candidates = []
    for ticks, actor, context in sources:
        lag = rng.choice([1, 2, 3, 4, 6], len(ticks), p=[0.60, 0.21, 0.09, 0.07, 0.03])
        if context == "sleep":
            lag[:] = 1
        candidates.extend((int(t), actor, context) for t in ticks + lag if t < c.n)
    return sorted(candidates)


@dataclass(frozen=True)
class Preference:
    cool: int
    heat: int
    cool_trigger: float
    heat_trigger: float
    demand: float
    night_use: float
    recall: float
    jitter: float
    change_day: int
    delta: int


def preference(p, seed, days):
    rng = stream(seed, "preferences")
    demand = rng.normal(0, 1.44) + 1.7 * (0.5 - p.economy)
    return Preference(
        int(np.clip(np.rint(rng.normal(26, 1.25)), 20, 29)),
        int(np.clip(np.rint(rng.normal(22, 1.8)), 17, 28)),
        rng.normal(28, 1.12) - 0.68 * demand,
        rng.normal(14, 2.3) + 1.25 * demand if rng.random() < sigmoid(0.78 + demand) else -40,
        demand,
        sigmoid(rng.normal(0.2, 1.4) + 0.75 * demand),
        rng.beta(1.85, 1.9),
        rng.uniform(0.2, 1.3),
        int(rng.integers(0, days)) if rng.random() < 0.31 else -1,
        int(rng.choice([-2, -1, 1, 2])),
    )


def run_ac(c: Context, p: Profile, seed: int, s: Signals, variant: str):
    rng = stream(seed, "ac")
    n = c.n
    days = n // DAY
    pref = preference(p, seed, days)
    day = np.arange(days)
    shift = (day >= pref.change_day) * (pref.change_day >= 0) * pref.delta
    drift = lagged(rng.normal(0, 2.7, days), 0.945, 0)
    strain = lagged(rng.normal(0, 1.55, days), 0.73, 0)
    if variant == "stable":
        drift[:] = 0
        shift[:] = 0
    habitual = drift + shift
    temp = s["bedroom.air.temp"].astype(float)
    actions = []
    power = np.zeros(n, dtype="i2")
    modes = np.zeros(n, dtype="i2")
    targets = np.zeros(n, dtype="i2")
    residual = np.zeros(n)
    last_use = -DAY * 10
    previous = {}
    queries = intentions(c, seed)
    draws = rng.random((len(queries), 7))
    innovation = rng.normal(0, pref.jitter, len(queries))
    decay = rng.uniform(0.941, 0.978)
    efficiency = rng.uniform(0.58, 1.16)
    arrival_bias = rng.normal(-0.96, 1.42)

    def log(tick, actor, field, value):
        if tick < n:
            actions.append(Event(tick, tick, AC, field, value, Origin.PERSON, actor))

    for i, (t, actor, kind) in enumerate(queries):
        if t <= last_use + 1:
            continue
        others = c.rooms["bedroom"][t] - int(c["p1"][t] == 1)
        if (actor == "P2" and (not others or c["residents"][t] < 2)) or (
            actor == "P1" and c["p1"][t] != 1
        ):
            continue
        d = t // DAY
        u, recall, special, long_run, duration, retune, adjust = draws[i]
        room = temp[t] + residual[t]
        apparent = room + 0.038 * (s["bedroom.air.rh"][t] - 55) + 0.88 * c["exercise"][t]
        apparent += 0.09 * (c["temp"][t] - room) + strain[d] - habitual[d] * 0.46
        cool = apparent > 21.5
        gap = apparent - pref.cool_trigger if cool else pref.heat_trigger - apparent
        evening = kind == "sleep" or c["sleep"][t]
        context = {"entry": arrival_bias, "sleep": 0.85, "other": -2.75}[kind]
        persistence = 0.94 * (t - last_use < DAY * 1.25) if variant != "independent" else 0
        chance = sigmoid(gap / 1.35) * sigmoid(context + 0.85 * pref.demand + persistence)
        if u >= chance or (cool and room < 22) or (not cool and room > 21):
            continue
        key = (actor, cool)
        base = (pref.cool if cool else pref.heat) + habitual[d] + int(actor == "P2")
        start = base + innovation[i] + 0.55 * (evening and cool) - 0.8 * c["exercise"][t]
        if special < 0.055:
            start += -3 if cool else 3
        elif key in previous and recall < pref.recall and variant != "independent":
            start = previous[key]
        start = min(start, floor(room)) if cool else max(start, ceil(room))
        target = max(16, min(30, round(start)))
        long = long_run < pref.night_use * (1 if cool else 0.47)
        if long and (c.slot[t] >= 101 or c.slot[t] < 24):
            length = int((41 - int(c.slot[t])) % DAY + 8 * duration)
        else:
            length = int(4 + (6 + 31 * sigmoid(pref.demand)) * duration)
        end = min(n, t + length)
        log(t, actor, "mode", Mode.COOL.value if cool else Mode.HEAT.value)
        log(t, actor, "target", target)
        j = t
        offset = residual[t]
        while j < end:
            if j > t + 2 and c["people"][j] == 0:
                break
            now = temp[j] + offset
            if j == t + 6 and retune < 0.15:
                revised = max(16, min(30, target + (1 if adjust < 0.5 else -1)))
                if revised != target:
                    target = revised
                    log(j, actor, "target", target)
            sign = -1 if cool else 1
            load = max(0, min(1, 0.07 + 0.39 * (target - now) * sign))
            power[j] = round(48 + (1030 if cool else 1290) * load)
            targets[j] = target
            modes[j] = 1 if cool else 2
            residual[j] = offset
            offset = decay * offset + sign * efficiency * load
            j += 1
        previous[key] = target
        last_use = j
        log(j, actor, "mode", Mode.OFF.value)
        # Propagate past the calendar boundary. A subsequent run takes over the remaining offset.
        k = min(n - j, 3 * DAY)
        residual[j : j + k] = offset * decay ** np.arange(k)

    s.put(AC + ".mode", modes, "mode")
    s.put(AC + ".on", modes > 0)
    s.put(AC + ".target", targets, "°C")
    s.put(AC + ".watts", power, "W")
    s.put(AC + ".fan", (modes > 0).astype("i2") + power // 530, "level")
    s.values["bedroom.air.temp"] = (temp + residual).astype("f4")
    s.put("bedroom.thermometer.temp", s["bedroom.air.temp"], "°C", 10, 2, 0.35)
    s.values["bedroom.air.rh"] = np.clip(s["bedroom.air.rh"] - np.abs(residual) * 0.82, 10, 99)
    s.values["bedroom.air.wall"] += lagged(residual, 0.968, 0)
    return actions, {"day": day, "habit_offset": habitual, "shift": shift, "strain": strain}


VARIANTS = ("original", "revised", "forced_entry", "stable", "independent", "shuffled")


def generate(cohort: Cohort, index: int, variant: str = "revised") -> World:
    if variant not in VARIANTS:
        raise ValueError(variant)
    if variant == "original":
        original = simulate(cohort, index)
        return World(original.signals, [e for a in original.actual for e in a.events], {})
    seed, days = cohort.seed_at(index), cohort.days
    p = sample_profile(cohort.key(index), seed, days)
    c = calendar(p, seed, days, False) if variant == "forced_entry" else itinerary(p, seed, days)
    climate(c, p, seed, shuffle=variant == "shuffled")
    s = Signals(c.n)
    watts = routines(c, p, seed, s)
    watts += envelope(c, p, seed, s, False)
    thermal_mass(c, p, s)
    net = distributed_energy(c, p, seed, s, watts)
    base = net.clip(0) * c["price"] * STEP_MIN / 60000
    s.put("home.meter.base_cost", base.reshape(days, DAY).cumsum(axis=1).ravel(), "CNY", 100)
    commands, latent = run_ac(c, p, seed, s, variant)
    net += s[AC + ".watts"]
    s.put("home.meter.net", net, "W", 1, 1, 4)
    kwh = net.clip(0) * STEP_MIN / 60000
    s.put("home.meter.import", np.cumsum(kwh), "kWh", 1000)
    costs = np.cumsum(kwh * c["price"])
    s.put("home.meter.cost", costs, "CNY", 100)
    s.put("home.meter.rolling30", costs - np.r_[np.zeros(30 * DAY), costs][: c.n], "CNY", 100, 6)
    return World(s, commands, latent)
