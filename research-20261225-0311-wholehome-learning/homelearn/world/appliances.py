"""Domestic routines and loads. State changes influence heat, ventilation and energy budgets."""

import numpy as np

from homelearn.channels import Signals
from homelearn.world.calendar import Context, lagged, run_for
from homelearn.world.house import Profile, stream


def routines(c: Context, p: Profile, seed: int, s: Signals):
    rng = stream(seed, "routines")
    n, slot, day = c.n, c.slot, c.day
    days = len(c.anchor)
    put = s.put
    equipment = np.zeros(n)

    def load(device, on, watts, operation="on"):
        state = np.asarray(on, bool)
        put(device + "." + operation, state)
        draw = np.where(state, watts, 0)
        put(device + ".watts", draw, "W")
        equipment[:] += draw
        return state

    def once(freq, start, end, length, needs_home=True):
        days_used = rng.random(days) < freq
        initial = (slot == rng.integers(start, end, days)[day]) & days_used[day]
        return run_for(initial & ((c["people"] > 0) if needs_home else ~c["trip"]), length)

    for name in ["day_of_year", "weekday", "holiday", "workday", "remote", "trip"]:
        put(
            "home.calendar." + name,
            c[name],
            "index" if name in ("weekday", "day_of_year") else "bool",
            source="calendar",
        )
    put("home.calendar.hour", slot / 6, "h", 10, source="calendar")
    for name in ["residents", "people", "guests", "p1", "exercise", "sleep"]:
        put(
            "home.occupancy." + name,
            c[name],
            {"p1": "zone", "exercise": "bool", "sleep": "bool"}.get(name, "count"),
        )
    bedroom = c["p1"] == 1
    put("home.occupancy.bedroom_entry", bedroom & ~np.r_[False, bedroom[:-1]])
    put("home.tariff.price", c["price"], "CNY/kWh", 100, source="calendar")
    put("home.tariff.budget", p.budget, "CNY", source="profile")
    for name, unit, scale, every, jitter in [
        ("temp", "°C", 10, 2, 0.22),
        ("rh", "%", 1, 2, 1.2),
        ("rain", "mm/h", 10, 3, 0.02),
        ("wind", "m/s", 10, 3, 0.08),
        ("sun", "W/m²", 1, 2, 2),
        ("pressure", "hPa", 10, 6, 0.13),
    ]:
        put("outside.station." + name, c[name], unit, scale, every, jitter)
    put("outside.pollution.pm25", c["pm"], "µg/m³", 1, 3, 1)

    changes = np.diff(c["people"], prepend=c["people"][0])
    door = (changes != 0) | ((rng.random(n) < 0.001) & (c["people"] != 0))
    put("entry.contact.open", door)
    put("entry.lock.locked", ~door)
    put("entry.camera_event.approach", (changes > 0) | (rng.random(n) < 0.003))
    put("entry.bell.ring", (np.diff(c["guests"], prepend=0) > 0) | (rng.random(n) < 0.001))
    hob = load("kitchen.hob", c["cooking"], 1240)
    load("kitchen.hood", run_for(hob, 2), 110)
    load("kitchen.fridge", (slot % 4 < 2) | (c["temp"] > 31), 92, "compressor")
    put("kitchen.fridge.open", hob & (rng.random(n) < 0.4))
    put(
        "kitchen.fridge.temp",
        3.5 + 1.1 * np.sin(slot * np.pi / 2) + s["kitchen.fridge.open"],
        "°C",
        10,
        3,
        0.1,
    )
    load("kitchen.oven", once(0.19, 100, 117, 4), 1520)
    load("kitchen.rice", once(0.72, 96, 112, 5), 580)
    dish = load("kitchen.dishwasher", once(0.65, 119, 137, 7), 820)
    put("kitchen.gas_alarm.alarm", hob & (rng.random(n) < 0.0009))
    put("kitchen.tap.litres", hob * rng.uniform(1, 7, n) + dish * 1.25, "L", 10)
    shower = c["shower"] | once(min(0.54, (p.home.people - 1) * 0.19), 37, 60, 2)
    put("bath.shower.on", shower)
    put("bath.shower.litres", shower * rng.uniform(22, 50, n), "L", 10)
    load("bath.exhaust", run_for(shower, 4), 44)
    load("bath.heater", shower & (c["temp"] < 19), 1840)
    hot = load("bath.water_heater", run_for(shower, 5), 1580)
    put("bath.water_heater.temp", 50 + lagged(9 * hot - 8 * shower, 0.75, 0), "°C", 10, 2, 0.3)
    put("bath.toilet.flush", rng.random(n) < 0.027 * c["residents"])
    leak = once(0.003, 30, 135, 6)
    put("bath.leak.wet", leak)
    put("bath.tap.litres", s["bath.toilet.flush"] * 6 + leak * 2 + (c.rooms["bath"] > 0) * 0.8, "L", 10)
    wash = load("balcony.washer", once(0.27 + 0.09 * p.home.people, 45, 114, 6), 450)
    put("balcony.washer.litres", wash * 8, "L")
    dryer = load(
        "balcony.dryer", run_for((np.diff(wash.astype(int), prepend=0) < 0) & (c["rh"] > 55), 6), 1120
    )
    put("balcony.rack.extended", run_for(wash & ~dryer, 28) & (c["rain"] == 0))
    water = sum(s[k] for k in s.spec if k.endswith(".litres"))
    put("home.water.flow", water, "L", 10)
    put("home.water.total", np.cumsum(water, dtype=float), "L")
    put("home.safety.alarm", leak | s["kitchen.gas_alarm.alarm"])
    load(
        "living.tv",
        (slot >= 113) & (slot < 139) & (c.rooms["living"] > 0) & (rng.random(days)[day] < 0.72),
        130,
    )
    load("living.audio", s["living.tv.on"] | (c["guests"] > 0), 38)
    vacuum = load("living.vacuum", once(0.58, 60, 97, 6, False), 65)
    put("living.vacuum.battery", 100 - lagged(65 * vacuum, 0.83, 0), "%", 1, 3, 0.2)
    put("living.router.clients", 6 + 2 * c["people"] + rng.integers(0, 3, n), "count", 1, 3)
    load("study.console", c["gaming"], 240)
    load("study.computer", c.rooms["study"] > 0, 135 + 220 * c["gaming"])
    put("study.desk.occupied", c.rooms["study"] > 0)
    put("bedroom.bed.occupied", c["sleep"])
    load("bedroom.fan", (c["temp"] > 25) & (c.rooms["bedroom"] > 0), 43)
    load("bedroom.dehumidifier", (c["rh"] > 77) & (c["temp"] > 21) & (c["people"] > 0), 280)
    load("study.humidifier", (c["rh"] < 40) & (c.rooms["study"] > 0), 31)
    load("living.purifier", (c["pm"] > 30) & (c["people"] > 0), 49)
    load("living.ventilator", (c["people"] >= 3) | (slot % 12 < 2), 78)
    load("living.ac", (c.rooms["living"] > 0) & ((c["temp"] > 27) | (c["temp"] < 11)), 920)
    put("living.ac.mode", s["living.ac.on"] * np.where(c["temp"] > 27, 1, 2), "mode")
    put("living.ac.target", np.where(c["temp"] > 27, 26, 21), "°C")
    return equipment


def distributed_energy(c: Context, p: Profile, seed: int, s: Signals, watts):
    """Optional assets are absent in some homes. Net draw is signed for solar export."""
    rng = stream(seed, "der")
    net = watts + 36
    options = p.home.devices
    if "home.pv" in options:
        generated = np.minimum(c["sun"] * rng.uniform(2, 5.6), 5000)
        net = net - generated
        s.put("home.pv.generation", generated, "W")
    if "home.battery" in options:
        # One partial charge/discharge cycle. State of charge is integrated from the signed flow.
        charge = np.select([c.slot < 24, (c.slot >= 102) & (c.slot < 126)], [720, -648], default=0)
        soc = 18 + np.cumsum(np.where(charge > 0, charge * 0.9, charge)) / 6 / 45
        s.put("home.battery.flow", charge, "W")
        s.put("home.battery.soc", soc, "%", 10, 2, 0.1)
        net = net + charge
    if "home.ev" in options:
        connected = (c["p1"] != 0) & ((c.slot > 118) | (c.slot < 46))
        charge = connected & (c.slot < 26) & (rng.random(len(c.anchor))[c.day] < 0.56)
        s.put("home.ev.connected", connected)
        s.put("home.ev.charge", charge * 3500, "W")
        net = net + charge * 3500
    if "home.robot_pet" in options:
        s.put("home.robot_pet.moving", (rng.random(c.n) < 0.09) & (c["people"] > 0))
    return net
