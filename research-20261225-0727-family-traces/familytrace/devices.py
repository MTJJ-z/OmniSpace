"""Produce local loads from committed activities. An appliance owns the rest of its cycle."""

from dataclasses import dataclass

import numpy as np
from homelearn.world.house import stream
from numba import njit

from .layout import (
    BALCONY,
    BATH,
    BED,
    CLEAN,
    COOK,
    DAY,
    DESK,
    ENTRY,
    GAME,
    KITCHEN,
    LAUNDRY,
    LIVING,
    MOVING,
    OUT,
    PREP,
    REST,
    ROOMS,
    SHOWER,
    SLEEP,
    STUDY,
    TV,
    WASH,
    Life,
    N,
    edges,
    past,
    rises,
)

# Phases contain duration in minutes, nominal watts and litres per phase. Synthetic settings.
WASH_PROGRAM = (
    (5, 45, 15),
    (13, 1720, 0),
    (24, 100, 0),
    (3, 48, 0),
    (6, 105, 13),
    (9, 90, 0),
    (5, 95, 12),
    (8, 340, 0),
)
DISH_PROGRAM = ((6, 65, 3), (16, 1510, 0), (23, 98, 0), (6, 95, 4), (9, 1440, 3), (16, 32, 0))
RICE_PROGRAM = ((16, 680, 0), (12, 285, 0), (9, 73, 0), (34, 32, 0))


def machine(size, starts, rng, phases, eco=False):
    watts = np.zeros(size, np.int16)
    litres = np.zeros(size, np.float32)
    end = 0
    for t in starts:
        if t <= end:
            continue
        cursor = t
        factor = rng.uniform(0.89, 1.1)
        speed = rng.uniform(0.78, 1.32)
        temperature = (
            rng.choice([0.12, 0.6, 1, 1.45, 2.18], p=[0.15, 0.23, 0.39, 0.16, 0.07]) if eco else 1.0
        )
        for minutes, power, volume in phases:
            length = max(1, round(minutes * speed * (temperature if power > 1400 else 1)))
            stop = cursor + length
            watts[cursor:stop] = round(power * factor)
            if volume:
                litres[cursor:stop] = volume * rng.uniform(0.87, 1.12) / length
            cursor = stop
        end = cursor
    return watts, litres


@njit(cache=True)
def _presence(zone, task, moving):
    m, n = zone.shape
    occupied = np.zeros((n, N), np.int8)
    active = np.zeros_like(occupied)
    awake = np.zeros_like(occupied)
    crossing = np.zeros_like(occupied)
    in_bed = np.zeros(n, np.bool_)
    for i in range(m):
        for t in range(n):
            r = zone[i, t]
            if r == OUT:
                continue
            occupied[t, r] += 1
            a = task[i, t]
            if a != SLEEP:
                awake[t, r] += 1
            if a == SLEEP or a == REST:
                if r == BED:
                    in_bed[t] = True
            if t and zone[i, t - 1] != r:
                crossing[t, r] = 1
            if moving[a] or (t and zone[i, t - 1] != r):
                active[t, r] += 1
    return occupied, active, awake, crossing, in_bed


@dataclass
class Loads:
    life: Life
    occupied: np.ndarray
    active: np.ndarray
    awake: np.ndarray
    crossing: np.ndarray
    window: np.ndarray
    heat: np.ndarray
    signals: dict[str, np.ndarray]
    exterior: np.ndarray
    light: np.ndarray

    def __getitem__(self, k):
        return self.signals[k]


def _lights_and_windows(life, rng, awake, crossing, exterior, hob):
    n = life.n
    windows = np.zeros((n, N), np.bool_)
    light = np.zeros((n, N), np.bool_)
    for r in range(N):
        forget = rng.beta(1.15, 14)
        occupied = awake[:, r] > 0
        starts, ends = edges(occupied)
        # A forgotten light can outlive the activity. Morning daylight can suppress switch-on.
        for a, b in zip(starts, ends, strict=True):
            chance = 0.96 if r in (BATH, ENTRY) else (0.88 if exterior[a, 2] < 100 else 0.18)
            if rng.random() < chance:
                delay = rng.integers(27, 202) if rng.random() < forget else rng.integers(0, 5)
                if r == BED and life.task[0, max(0, b - 1)] == REST and rng.random() < 0.95:
                    delay = 0
                light[a : b + delay, r] = True
        if r == ENTRY:
            continue
        visits = np.flatnonzero(crossing[:, r])
        if r == KITCHEN:
            visits = np.union1d(visits, rises(hob > 0) + 4)
            visits = visits[visits < n]
        suitable = (exterior[visits, 0] > 10) & (exterior[visits, 0] < 30)
        spill = (r == KITCHEN) & (hob[visits] > 0)
        chance = np.where(spill, 0.34, np.where(suitable, 0.135, 0.017))
        for t in visits[rng.random(len(visits)) < chance]:
            if awake[t, r] > 0:
                length = int(np.clip(rng.lognormal(3.7, 0.9), 4, 480))
                windows[t : t + length, r] = True
    return light, windows


def appliances(life: Life):
    n = life.n
    rng = stream(life.case.seed, "routine-v1")
    occupied, active, awake, crossing, in_bed = _presence(life.zone, life.task, MOVING)
    s = {}
    heat = np.zeros((n, N), np.float32)

    def load(room, device, watts, heat_fraction=0.9):
        s[ROOMS[room] + "." + device + ".watts"] = np.asarray(watts, dtype=np.int16)
        heat[:, room] += heat_fraction * s[ROOMS[room] + "." + device + ".watts"]

    def doing(activity):
        return (life.task == activity).any(axis=0)

    # Piecewise constant exterior, exactly aligned to the earlier ten-minute baseline.
    exterior = (
        np.column_stack([life.calendar[k] for k in ("temp", "rh", "sun", "pm", "wind")])
        .astype("f4")
        .repeat(10, axis=0)
    )
    s["entry.bell.ring"] = life.flags["bell"]
    s["entry.contact.open"] = door = (
        life.flags["arrival"] | life.flags["departure"] | life.flags["pickup"]
    )
    unlocked = past(door, int(rng.integers(2, 8)))
    for t in rises(door):
        if rng.random() < 0.065:
            unlocked[t : t + int(rng.integers(12, 190))] = True
    s["entry.lock.locked"] = ~unlocked
    s["bedroom.bed.occupied"] = in_bed
    s["study.desk.occupied"] = doing(DESK) | doing(GAME)
    hob = np.zeros(n, np.int16)
    fridge = np.zeros(n, bool)
    for a, b in zip(*edges(doing(COOK)), strict=True):
        hob[a:b] = int(rng.integers(770, 1610))
        hob[a : min(a + 4, b)] = int(rng.integers(1570, 2210))
    hob[life.flags["simmer"]] = int(rng.integers(180, 420))
    load(KITCHEN, "hob", hob, 0.48)
    hood = np.zeros(n, bool)
    for t, u in zip(*edges(hob > 0), strict=True):
        if rng.random() < 0.83:
            hood[t : u + int(rng.integers(1, 18))] = True
    load(KITCHEN, "hood", hood * 98, 0.33)
    prep = rises(doing(PREP))
    fridge[prep] = True
    snack = rises(occupied[:, KITCHEN] > 0)
    fridge[snack[rng.random(len(snack)) < 0.29]] = True
    s["kitchen.fridge.open"] = fridge
    selected = prep[(prep % DAY > 630) & (rng.random(len(prep)) < 0.57)]
    rice, _ = machine(n, selected, rng, RICE_PROGRAM)
    load(KITCHEN, "rice", rice, 0.70)
    clean = rises(doing(CLEAN))
    wash, water = machine(n, rises(doing(LAUNDRY)), rng, WASH_PROGRAM, True)
    load(BALCONY, "washer", wash, 0.23)
    s["balcony.washer.flow"] = water
    dish, water = machine(
        n, clean[(clean % DAY > 1020) & (rng.random(len(clean)) < 0.62)], rng, DISH_PROGRAM
    )
    load(KITCHEN, "dishwasher", dish, 0.36)
    s["kitchen.dishwasher.flow"] = water
    s["kitchen.tap.flow"] = ((doing(CLEAN) | doing(PREP)) * rng.uniform(0.05, 1.5, n)).astype("f4")
    s["bath.tap.flow"] = (doing(WASH) * rng.uniform(0.4, 1.4, n)).astype("f4")
    shower = doing(SHOWER)
    shower_flow = np.zeros(n, np.float32)
    exhaust = np.zeros(n, np.int16)
    for a, b in zip(*edges(shower), strict=True):
        shower_flow[a:b] = rng.uniform(4.5, 8.8)
        if rng.random() < 0.70:
            exhaust[a : b + int(rng.integers(2, 32))] = 43
    s["bath.shower.flow"] = shower_flow
    load(BATH, "exhaust", exhaust, 0.18)
    s["home.water.flow"] = sum(v for k, v in s.items() if k.endswith(".flow"))
    load(STUDY, "computer", doing(DESK) * 115 + doing(GAME) * 255)
    load(LIVING, "tv", doing(TV) * int(rng.integers(67, 169)))
    load(LIVING, "audio", doing(TV) * 26)
    cleaner = np.zeros(n, bool)
    for day in range(life.case.days):
        if rng.random() < 0.42:
            a = day * DAY + int(rng.integers(554, 970))
            cleaner[a : a + int(rng.integers(19, 58))] = True
    load(LIVING, "vacuum", cleaner * 53)
    light, windows = _lights_and_windows(life, rng, awake, crossing, exterior, hob)
    for r, name in enumerate(ROOMS):
        s[name + ".light.on"] = light[:, r]
        s[name + ".window.open"] = windows[:, r]
        load(r, "light", light[:, r] * int(rng.integers(6, 39)))
    idle = rng.integers(19, 69) + rng.integers(0, 12, n // 15).repeat(15)
    load(LIVING, "standby", idle)
    # Individual phones may be left at home. Wi-Fi sees devices, not named occupants.
    count = np.zeros(n, np.int16)
    for i in range(life.members):
        connected = np.zeros(n, bool)
        for a, b in zip(*edges(life.zone[i] != OUT), strict=True):
            if rng.random() < 0.96:
                delay = int(rng.integers(-1, 6))
                lag = int(rng.integers(1, 14)) if rng.random() < 0.95 else int(rng.integers(30, 500))
                connected[max(0, a + delay) : b + lag] = True
        count += connected
    s["living.router.clients"] = count + int(rng.integers(2, 11))
    return Loads(life, occupied, active, awake, crossing, windows, heat, s, exterior, light)
