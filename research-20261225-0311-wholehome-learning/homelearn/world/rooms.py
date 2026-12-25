"""Low-order thermal and air-quality proxies for synthetic, coupled rooms."""

import numpy as np

from homelearn.channels import Signals
from homelearn.world.calendar import Context, lagged, run_for
from homelearn.world.house import CONNECTIONS, Profile, stream


def envelope(c: Context, p: Profile, seed: int, s: Signals, alternate: bool):
    n = c.n
    orientation = {"N": 0.52, "E": 0.71, "S": 1, "W": 1.16}[p.home.orientation]
    # Background heating in cold homes limits extreme winter indoor temperatures.
    outside = c["temp"]
    base = np.maximum(12 + 0.12 * outside, 21.5 + 0.73 * (outside - 18))
    core = lagged(base, p.inertia, 22)
    shell = lagged(core, 0.992, 22)
    if alternate:
        core = 0.44 * lagged(base, 0.90, 22) + 0.56 * lagged(base, 0.994, 22)
    watts = np.zeros(n)
    temperature = {}
    for room, count in c.rooms.items():
        rng = stream(seed, room)

        def add(name, values, *args, prefix=room):
            return s.put(prefix + "." + name, values, *args)

        occupied = count > 0
        add("presence.count", count, "count")
        add("presence.motion", occupied & ((rng.random(n) < 0.71) & ~(c["sleep"] & (room == "bedroom"))))
        curtain = add("curtain.open", (c.slot >= 42) & (c.slot < 110) & (c["sun"] < 810))
        window = add(
            "window.open",
            run_for((rng.random(n) < 0.038) & occupied, 9)
            & (outside > 12)
            & (outside < 30)
            & (c["rain"] < 0.2)
            & (c["pm"] < 47)
            & ~c["trip"],
        )
        solar = c["sun"] * orientation * rng.uniform(0.25, 0.92) * np.where(curtain, 1, 0.14)
        light = add(
            "light.on", run_for(occupied, 2) & (solar < 41) & ~(c["sleep"] & (room == "bedroom"))
        )
        light_w = add("light.watts", light * rng.integers(9, 34), "W")
        add("light.lux", solar * 6 + light * 320, "lx", 1, 1, 3)
        add("light.kelvin", light * np.where(c.slot >= 112, 3000, 4500), "K")
        appliance = add("outlet.watts", occupied * rng.uniform(3, 18, n), "W")
        watts += light_w + appliance
        fan = s["living.ventilator.on"] * 0.25
        heat = 0.6 * count + solar / 355 + 0.035 * p.home.level
        moisture = 0
        pollutant = 0
        noise = 0
        if room == "kitchen":
            fan = fan + 0.7 * s["kitchen.hood.on"]
            heat += 3.8 * c["cooking"] + 1.6 * s["kitchen.oven.on"]
            pollutant = 115 * c["cooking"]
            moisture = 17 * c["cooking"]
            noise = 24 * c["cooking"]
        elif room == "bath":
            fan = fan + 0.67 * s["bath.exhaust.on"]
            heat += 4.3 * s["bath.heater.on"] + 1.8 * s["bath.shower.on"]
            moisture = 66 * s["bath.shower.on"]
            noise = 32 * s["bath.shower.on"]
        elif room == "living":
            heat += s["living.ac.on"] * np.clip(23.5 - core, -7, 7)
            noise = 24 * s["living.audio.on"] + 32 * s["living.vacuum.on"]
        elif room == "study":
            heat += 1.7 * s["study.computer.on"]
            moisture = 15 * s["study.humidifier.on"]
            noise = 21 * c["gaming"]
        elif room == "bedroom":
            moisture = -14 * s["bedroom.dehumidifier.on"]
        elif room == "balcony":
            heat += 2 * s["balcony.dryer.on"]
            noise = 29 * s["balcony.washer.on"]
        add(
            "sound.db",
            27 + noise + occupied * 9 + np.minimum(12, 4 * count) + window * 8,
            "dBA",
            1,
            2,
            1.2,
        )
        add(
            "smoke.alert", (rng.random(n) < 0.000025) & (c["cooking"] if room == "kitchen" else occupied)
        )
        airing = np.minimum(0.94, 0.55 * window + fan)
        humidity = np.clip(
            lagged(46 + 0.48 * (c["rh"] - 47) + moisture + count * 1.6 - 0.06 * solar / 10, 0.83, 55),
            15,
            98,
        )
        co2 = lagged(425 + (170 + 45 * count) * count * (1 - airing), 0.86, 500)
        pm = lagged(
            c["pm"] * (0.59 + 0.37 * window) + pollutant * (1 - airing) + c["cooking"] * 6, 0.78, 12
        )
        if room == "living":
            pm = pm * (1 - 0.56 * lagged(s["living.purifier.on"], 0.84, 0))
        add("air.rh", humidity, "%", 1, 1, 1.1)
        add("air.co2", co2, "ppm", 1, 3, 9)
        add("air.pm25", pm, "µg/m³", 1, 3, 1)
        add("air.pm10", 1.46 * pm + count * 3, "µg/m³", 1, 6, 2)
        add("air.voc", lagged(80 + 45 * count + 2 * pollutant + pm, 0.78, 100), "ppb", 1, 6, 3)
        add("air.exchange", 0.3 + airing * 2.5, "1/h", 10, 3, 0.03)
        temperature[room] = (
            0.83 * core
            + 0.17 * shell
            + lagged(heat + 0.42 * window * (outside - core), 0.846, 0)
            + rng.uniform(-0.85, 0.5)
        )
    for room, adjacent in CONNECTIONS.items():
        t = temperature[room]
        shared = sum(temperature.get(r, outside) for r in adjacent) / len(adjacent)
        result = (0.94 * t + 0.06 * shared) if room != "balcony" else 0.62 * outside + 0.38 * t
        s.put(room + ".air.temp", result, "°C", 10, 1, 0.15)
        s.put(room + ".air.wall", lagged(result, 0.968, 22), "°C", 10, 6, 0.1)
    return watts
