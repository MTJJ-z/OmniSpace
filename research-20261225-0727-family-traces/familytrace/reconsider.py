"""Closed-loop bedroom setpoint reconsideration with an unchanged room, weather and load model."""

import numpy as np
from homelearn.world.house import stream
from numba import njit
from realism.world import preference

from . import building as plant
from .comfort import AT, DURATION, PERSON, RETUNE, compressor, decide
from .layout import BATH, BED, DAY, DOORS, KITCHEN, LIVING, SLEEP, STUDY, WALK, N, rises


def reviews(life):
    """An awake resident can reach for the remote, even if a housemate started the unit."""
    rows = []
    seed = life.case.seed
    for i in range(life.members):
        rng = stream(seed, f"remote-review/{i}")
        pref = preference(life.profile, seed if i == 0 else seed + i, life.case.days)
        awake = (life.zone[i] == BED) & (life.task[i] != SLEEP) & (life.task[i] != WALK)
        habit = rng.uniform(16, 57)
        a = rises(awake)
        arrival = a + rng.integers(1, 9, len(a))
        arrival = arrival[arrival < life.n]
        at = np.union1d(arrival[awake[arrival]], np.flatnonzero(awake & (rng.random(life.n) < 1 / habit)))
        sensitivity = rng.beta(1.6, 2.8)
        for t in at:
            drift = pref.delta * (pref.change_day >= 0 and t // DAY >= pref.change_day)
            noise = rng.normal(0, pref.jitter * 0.5)
            rows.append(
                (t, i, pref.cool + drift + noise, pref.heat + drift + noise, sensitivity, rng.random())
            )
    return np.array(sorted(rows), dtype=float).reshape(-1, 6)


@njit(cache=True)
def reconsider(row, mode, target, temp, rh):
    """One button press towards an individual's preferred setting, conditional on current discomfort."""
    wish = row[mode + 1]
    gap = wish - target
    if abs(gap) < 0.55:
        return target
    feels = temp + 0.038 * (rh - 55)
    direction = 1 if gap > 0 else -1
    discomfort = direction * (wish - feels)
    chance = row[4] / (1.0 + np.exp(-(0.83 * discomfort + 0.57 * abs(gap) - 1.05)))
    if row[5] >= chance:
        return target
    return max(16, min(30, target + direction))


@njit(cache=True)
def local_loads(
    prev, y, weather, state, occ, awake, x, mode, lounge, idle, tank, tank_size, box, fridge_rate
):
    """Adapter for the frozen room controls. Parity with the original integrator is checked on replay."""
    running = box > (3.25 if prev[plant.FRIDGE_W] else 5.95)
    y[plant.FRIDGE_C], y[plant.FRIDGE_W] = box, 92 * running
    box += (
        fridge_rate * (0.0062 * (state[KITCHEN, plant.TEMP] - box) - 0.248 * running)
        + 0.61 * x[plant.FRIDGE]
    )
    heating = tank < (56.0 if prev[plant.TANK_W] else 47.0)
    y[plant.TANK_C], y[plant.TANK_W] = tank, 2000 * heating
    inlet = min(27.0, max(6.0, weather[0] * 0.49 + 11.0))
    hot = x[plant.SHOWER] * min(1.0, max(0.0, (39.0 - inlet) / max(0.01, tank - inlet)))
    tank += (inlet - tank) * hot / tank_size + (
        y[plant.TANK_W] - 1.37 * (tank - state[BATH, plant.TEMP])
    ) * 60 / (4186 * tank_size)
    present = occ.sum() > 0
    room = state[BED, plant.TEMP]
    humid_bed = 100 * state[BED, plant.VAPOUR] / plant.saturation(room)
    living = state[LIVING, plant.TEMP]
    if x[plant.SHOWER] > 0 and state[BATH, plant.TEMP] < (24 if prev[plant.BATH_W] else 18):
        y[plant.BATH_W] = 1550
    if occ[BED] and room > (25.6 if prev[plant.FAN_W] else 27.7) and mode != 2:
        y[plant.FAN_W] = 43
    if present and humid_bed > (65 if prev[plant.DRY_W] else 80) and room > 20 and mode != 1:
        y[plant.DRY_W] = 280
    if occ[STUDY] and 100 * state[STUDY, plant.VAPOUR] / plant.saturation(state[STUDY, plant.TEMP]) < (
        47 if prev[plant.HUM_W] else 33
    ):
        y[plant.HUM_W] = 31
    if present and state[LIVING, plant.PM] > (15 if prev[plant.FILTER_W] else 34):
        y[plant.FILTER_W] = 49
    if present and state[LIVING, plant.CO2] > (740 if prev[plant.VENT_W] else 1180):
        y[plant.VENT_W] = 76
    if idle >= 17:
        lounge = 0
    if not lounge and awake[LIVING]:
        lounge = 1 if living > 28.5 else 2 if living < 13.0 else 0
    if (lounge == 1 and living < 25.0) or (lounge == 2 and living > 22.0):
        lounge = 0
    y[plant.LIVING_MODE] = lounge
    return tank, box, lounge, humid_bed


@njit(cache=True)
def trajectory(
    exterior,
    occupied,
    awake,
    zone,
    activity,
    window,
    power,
    driver,
    requests,
    attend,
    area,
    flows,
    conduct,
    glazing,
    shell,
    tank_size,
    fridge_rate,
    aspect,
    people,
    state,
    reference,
):
    n = len(exterior)
    delta = np.empty_like(state)
    history = np.empty((n, N, 6), np.float32)
    outputs = np.zeros((n, len(plant.OUTPUTS)), np.float32)
    amendments = np.zeros(n, np.int8)
    previous = np.zeros((people, 3), np.int32)
    box, tank = 4.6, 52.0
    mode = lounge = target = 0
    until = change = next_press = 0
    last_off = -2 * DAY
    actor = -1
    enabled = other = False
    empty = idle = request = review = 0
    hvac = np.zeros(N)
    prev = np.zeros(len(plant.OUTPUTS), np.float32)
    for t in range(n):
        x, y = driver[t], outputs[t]
        history[t] = state
        temp = state[BED, plant.TEMP]
        outside = exterior[t, 0]
        empty = 0 if occupied[t].sum() > 0 else empty + 1
        idle = 0 if occupied[t, LIVING] > 0 else idle + 1
        tank, box, lounge, rh = local_loads(
            prev,
            y,
            exterior[t],
            state,
            occupied[t],
            awake[t],
            x,
            mode,
            lounge,
            idle,
            tank,
            tank_size,
            box,
            fridge_rate,
        )
        y[plant.LIVING_W], hvac[LIVING], other = compressor(
            lounge, 26 if lounge == 1 else 21, state[LIVING, plant.TEMP], outside, other
        )
        if mode and (t >= until or empty >= 18):
            mode = target = 0
            last_off = t
        while request < len(requests) and requests[request, AT] == t:
            row = requests[request]
            if not mode and t - last_off > 8:
                mode, target = decide(row, temp, rh, previous, t - last_off < 1800, y[plant.FAN_W] > 0)
                if mode:
                    until = t + int(row[DURATION])
                    actor = int(row[PERSON])
                    y[plant.ACTOR] = actor + 1
                    next_press = t + (60 if reference else 4)
                    change = int(row[RETUNE])
            request += 1
        if reference:
            if (
                mode
                and t == next_press
                and change
                and zone[actor, t] == BED
                and activity[actor, t] != SLEEP
            ):
                altered = max(16, min(30, target + change))
                if altered != target:
                    amendments[t] = actor + 1
                previous[actor, mode] = target = altered
        else:
            while review < len(attend) and attend[review, 0] == t:
                if mode and t >= next_press:
                    altered = reconsider(attend[review], mode, target, temp, rh)
                    if altered != target:
                        by = int(attend[review, 1])
                        previous[by, mode] = target = altered
                        amendments[t] = by + 1
                        next_press = t + 8
                review += 1
        y[plant.MODE], y[plant.SET] = mode, target
        y[plant.BED_W], hvac[BED], enabled = compressor(mode, target, temp, outside, enabled)
        plant._advance(
            state,
            delta,
            area,
            glazing,
            shell,
            exterior[t],
            occupied[t],
            window[t],
            power[t],
            x,
            y,
            hvac,
            DOORS,
            flows,
            conduct,
            aspect,
        )
        prev = y
    return history, outputs, amendments


def solve(d, requests, *, reference=False):
    b = plant.dwelling(d)
    life = d.life
    events = reviews(life) if not reference else np.empty((0, 6))
    climate, meters, who = trajectory(
        d.exterior,
        d.occupied,
        d.awake,
        life.zone,
        life.task,
        d.window,
        d.heat,
        np.column_stack([d[k] for k in plant.DRIVERS]).astype(np.float32),
        requests,
        events,
        b.area,
        b.airflow,
        b.conductance,
        b.glazing,
        b.shell,
        b.tank,
        b.fridge,
        b.aspect,
        life.members,
        plant.initial_state(d.exterior),
        reference,
    )
    if (
        not np.isfinite(climate).all()
        or not np.isfinite(meters).all()
        or (climate[:, :, plant.VAPOUR : plant.CO2 + 1] < 0).any()
    ):
        raise ValueError("unphysical response")
    t = np.flatnonzero(who)
    i = who[t] - 1
    if not ((life.zone[i, t] == BED) & (life.task[i, t] != SLEEP)).all():
        raise ValueError("an absent or sleeping resident adjusted the unit")
    return plant.Building(d, climate, meters, plant.electric(d, meters)), who
