"""A minute of device feedback and symmetric heat and mass exchange. No telemetry dependencies."""

from dataclasses import dataclass

import numpy as np
from homelearn.world.house import stream
from numba import njit

from .comfort import AT, DURATION, PERSON, RETUNE, compressor, decide, opportunities
from .devices import Loads
from .layout import BALCONY, BATH, BED, DAY, DOORS, ENTRY, KITCHEN, LIVING, SLEEP, STUDY, N

TEMP, VAPOUR, PM, CO2, WALL, VOC = range(6)
(
    BED_W,
    MODE,
    SET,
    ACTOR,
    LIVING_W,
    LIVING_MODE,
    TANK_W,
    TANK_C,
    FRIDGE_W,
    FRIDGE_C,
    FAN_W,
    DRY_W,
    HUM_W,
    FILTER_W,
    BATH_W,
    VENT_W,
) = range(16)
OUTPUTS = (
    "bedroom.ac.watts",
    "bedroom.ac.mode",
    "bedroom.ac.target",
    "actor",
    "living.ac.watts",
    "living.ac.mode",
    "bath.water_heater.watts",
    "bath.water_heater.temp",
    "kitchen.fridge.watts",
    "kitchen.fridge.temp",
    "bedroom.fan.watts",
    "bedroom.dehumidifier.watts",
    "study.humidifier.watts",
    "living.purifier.watts",
    "bath.heater.watts",
    "living.ventilator.watts",
)
HOB, HOOD, SHOWER, EXHAUST, FRIDGE, FRONT = range(6)
DRIVERS = (
    "kitchen.hob.watts",
    "kitchen.hood.watts",
    "bath.shower.flow",
    "bath.exhaust.watts",
    "kitchen.fridge.open",
    "entry.contact.open",
)


@njit(cache=True)
def saturation(c):
    """Water vapour density in g/m³. Magnus approximation, for the synthetic room model."""
    return 216.7 * 6.112 * np.exp(17.62 * c / (243.12 + c)) / (273.15 + c)


@njit(cache=True)
def mix(adj, state, airflow, conductance, delta):
    """Flux pairs. Heat in W and transported concentration × m³/min, before volume scaling."""
    for j in range(adj.shape[0]):
        a, b = adj[j, 0], adj[j, 1]
        q = airflow[j]
        for k in (TEMP, VAPOUR, PM, CO2, VOC):
            factor = conductance[j] + 20.1 * q if k == TEMP else q
            amount = factor * (state[b, k] - state[a, k])
            delta[a, k] += amount
            delta[b, k] -= amount


@dataclass
class Dwelling:
    area: np.ndarray
    airflow: np.ndarray
    conductance: np.ndarray
    glazing: np.ndarray
    shell: float
    tank: float
    fridge: float
    aspect: float


def dwelling(data: Loads):
    p = data.life.profile
    rng = stream(data.life.case.seed, "construction")
    proportions = np.array([0.27, 0.16, 0.069, 0.089, 0.11, 0.058, 0.094, 0.15]) * rng.uniform(
        0.86, 1.14, N
    )
    area = p.home.area * proportions / proportions.sum()
    # Supply volumes, thermal conductances and appliance capacities are scenario parameters.
    airflow = rng.uniform(0.44, 2.35, len(DOORS))
    for i, (a, b) in enumerate(DOORS):
        if BATH in (a, b):
            airflow[i] *= 0.55
    glazing = rng.uniform(0.035, 0.115, N)
    glazing[ENTRY] *= 0.1
    glazing[BALCONY] *= 1.45
    return Dwelling(
        area,
        airflow,
        rng.uniform(3, 12, len(DOORS)),
        glazing,
        rng.uniform(0.52, 1.13),
        rng.uniform(55, 108),
        rng.uniform(0.78, 1.24),
        {"E": 0.8, "S": 1.0, "W": 1.11, "N": 0.5}[p.home.orientation],
    )


@njit(cache=True)
def _advance(
    state,
    delta,
    area,
    glazing,
    shell,
    weather,
    occupied,
    window,
    power,
    driver,
    watts,
    compressor_heat,
    links,
    flows,
    conduct,
    aspectheat,
):
    """Advance from the same pre-step state in every room. Neighbours cannot see a future room value."""
    delta.fill(0)
    mix(links, state, flows, conduct, delta)
    outside, rh, sun, out_pm, wind = weather
    vapor = saturation(outside) * rh / 100
    loss = 0.0
    for r in range(N):
        temp, moist, pm, co2, wall, voc = state[r]
        size = area[r]
        vol = size * 2.7
        people = occupied[r]
        ach = (0.28 + 0.04 * wind) + (4.6 + 0.42 * wind) * window[r]
        if r == ENTRY and driver[FRONT]:
            ach += 15.0
        if r == KITCHEN and driver[HOOD] > 0:
            ach += 4.6
        if r == BATH and driver[EXHAUST] > 0:
            ach += 3.8
        if r == BALCONY:
            ach += 1.7
        if r == LIVING and watts[VENT_W] > 0:
            ach += 1.0
        q = vol * ach / 60
        # Wall and air are different thermal stores. Exterior conduction, ventilation, sun and loads
        # are the only boundary terms. No minimum indoor temperature is imposed.
        internal = people * 66 + power[r] + compressor_heat[r]
        if r == KITCHEN:
            internal += watts[FRIDGE_W]
        elif r == BATH:
            internal += watts[BATH_W] + 0.022 * watts[TANK_W]
        elif r == BED:
            internal += watts[FAN_W] + watts[DRY_W]
        # Exterior shading reduces hot-season gains without clipping interior temperature.
        shade = 1 - 0.65 * min(1.0, max(0.0, (outside - 19.0) / 9.0))
        solar = sun * size * glazing[r] * 0.58 * aspectheat * shade
        through = 5.1 * size * (wall - temp)
        leakage = (outside - temp) * 20.1 * q
        skin = (outside - wall) * shell * size * (2.65 if r == BALCONY else 1.0)
        heat = delta[r, TEMP] + internal + through + leakage + 0.27 * solar
        delta[r, TEMP] = 60 * heat / (vol * 1206 * 6)
        delta[r, WALL] = 60 * (skin - through + 0.73 * solar) / (size * 102000)
        # Vapour, particles and CO2 travel along the same directed gradients.
        cooking = driver[HOB] / 1200 if r == KITCHEN else 0.0
        shower = driver[SHOWER] if r == BATH else 0.0
        wet = people * 0.74 + shower * 7.0 + cooking * 11.0
        if r == STUDY and watts[HUM_W] > 0:
            wet += 3.0
        if r == BED and watts[DRY_W] > 0:
            wet -= 4.2
        if compressor_heat[r] < 0:
            wet -= min(max(0.0, moist - 7.0) * 1.3, -compressor_heat[r] * 0.003)
        delta[r, VAPOUR] = (delta[r, VAPOUR] + q * (vapor - moist) + wet) / vol
        source = cooking * (510.0 if driver[HOOD] > 0 else 1770.0)
        clean = 3.1 if r == LIVING and watts[FILTER_W] > 0 else 0.0
        penetration = 0.97 if window[r] else 0.68
        delta[r, PM] = (
            delta[r, PM] + q * (out_pm * penetration - pm) + source - clean * pm
        ) / vol - 0.0038 * pm
        delta[r, CO2] = (delta[r, CO2] + q * (420.0 - co2) + people * 260.0) / vol
        delta[r, VOC] = (
            delta[r, VOC] + q * (54.0 - voc) + cooking * 1310.0 + people * 20.0
        ) / vol - 0.001 * max(0.0, voc - 50.0)
        loss += leakage
    for r in range(N):
        for k in range(6):
            state[r, k] += delta[r, k]
        state[r, VAPOUR] = max(0.0, min(state[r, VAPOUR], saturation(state[r, TEMP])))
    return loss


@njit(cache=True)
def _simulate(
    exterior,
    occupied,
    awake,
    zone,
    activity,
    window,
    power,
    driver,
    requests,
    area,
    flows,
    conduct,
    glazing,
    shell,
    tank_size,
    fridge_rate,
    aspect,
    links,
    people,
    initial,
):
    n = len(exterior)
    state = initial.copy()
    delta = np.empty_like(state)
    history = np.empty((n, N, 6), np.float32)
    outputs = np.zeros((n, len(OUTPUTS)), np.float32)
    previous = np.zeros((people, 3), np.int32)
    cold_box = 4.6
    heating = False
    running = False
    tank = 52.0
    fan = dry = humid = purify = vent = bath = False
    mode = lounge = target = 0
    until = adjust = change = last_off = 0
    last_off = -2 * DAY
    actor = -1
    compressor_on = other_on = False
    empty = idle = 0
    request = 0
    hvac = np.zeros(N)
    for t in range(n):
        x = driver[t]
        y = outputs[t]
        history[t] = state
        outdoors = exterior[t, 0]
        room = state[BED, TEMP]
        humid_bed = 100 * state[BED, VAPOUR] / saturation(room)
        living = state[LIVING, TEMP]
        present = occupied[t].sum() > 0
        empty = 0 if present else empty + 1
        idle = 0 if occupied[t, LIVING] > 0 else idle + 1
        # Thermostats sample the state before this minute's heat and water draws.
        running = cold_box > (3.25 if running else 5.95)
        y[FRIDGE_C], y[FRIDGE_W] = cold_box, 92 * running
        cold_box += (
            fridge_rate * (0.0062 * (state[KITCHEN, TEMP] - cold_box) - 0.248 * running)
            + 0.61 * x[FRIDGE]
        )
        heating = tank < (56.0 if heating else 47.0)
        y[TANK_C], y[TANK_W] = tank, 2000 * heating
        inlet = min(27.0, max(6.0, outdoors * 0.49 + 11.0))
        hot = x[SHOWER] * min(1.0, max(0.0, (39.0 - inlet) / max(0.01, tank - inlet)))
        tank += (inlet - tank) * hot / tank_size + (
            y[TANK_W] - 1.37 * (tank - state[BATH, TEMP])
        ) * 60 / (4186 * tank_size)
        # Local controls have separate turn-on and turn-off thresholds.
        bath = x[SHOWER] > 0 and state[BATH, TEMP] < (24 if bath else 18)
        fan = occupied[t, BED] > 0 and room > (25.6 if fan else 27.7) and mode != 2
        dry = present and humid_bed > (65 if dry else 80) and room > 20 and mode != 1
        humid = occupied[t, STUDY] > 0 and 100 * state[STUDY, VAPOUR] / saturation(state[STUDY, TEMP]) < (
            47 if humid else 33
        )
        purify = present and state[LIVING, PM] > (15 if purify else 34)
        vent = present and state[LIVING, CO2] > (740 if vent else 1180)
        y[FAN_W], y[DRY_W], y[HUM_W], y[FILTER_W], y[BATH_W], y[VENT_W] = (
            43 * fan,
            280 * dry,
            31 * humid,
            49 * purify,
            1550 * bath,
            76 * vent,
        )
        if idle >= 17:
            lounge = 0
        if not lounge and awake[t, LIVING]:
            lounge = 1 if living > 28.5 else 2 if living < 13.0 else 0
        if (lounge == 1 and living < 25.0) or (lounge == 2 and living > 22.0):
            lounge = 0
        y[LIVING_MODE] = lounge
        y[LIVING_W], hvac[LIVING], other_on = compressor(
            lounge, 26 if lounge == 1 else 21, living, outdoors, other_on
        )
        if mode and (t >= until or empty >= 18):
            mode = target = 0
            last_off = t
        while request < len(requests) and requests[request, AT] == t:
            row = requests[request]
            if not mode and t - last_off > 8:
                mode, target = decide(row, room, humid_bed, previous, t - last_off < 1800, fan)
                if mode:
                    until = t + int(row[DURATION])
                    actor = int(row[PERSON])
                    adjust, change = t + 60, int(row[RETUNE])
                    y[ACTOR] = actor + 1
            request += 1
        if mode and t == adjust and change and zone[actor, t] == BED and activity[actor, t] != SLEEP:
            target = max(16, min(30, target + change))
            previous[actor, mode] = target
        y[MODE], y[SET] = mode, target
        y[BED_W], hvac[BED], compressor_on = compressor(mode, target, room, outdoors, compressor_on)
        _advance(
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
            links,
            flows,
            conduct,
            aspect,
        )
    return history, outputs


def initial_state(exterior):
    outside, rh, _, pm, _ = exterior[0]
    temp = outside * 0.79 + 5.9
    wet = min(saturation(temp) * 0.87, saturation(outside) * rh / 100 + 0.45)
    return np.tile(np.array([temp, wet, pm * 0.6, 510.0, temp, 60.0], dtype=float), (N, 1))


@dataclass
class Building:
    loads: Loads
    climate: np.ndarray
    watts: np.ndarray
    electricity: dict[str, np.ndarray]

    def op(self, k):
        return self.watts[:, k]


def electric(data, output):
    p = data.life.profile
    rng = stream(data.life.case.seed, "local-power")
    n = data.life.n
    actual = {name: output[:, i] for i, name in enumerate(OUTPUTS) if name.endswith(".watts")}
    grid = np.zeros(n, np.float32)
    for k, v in (data.signals | actual).items():
        if k.endswith(".watts"):
            grid += v
    result = {}
    if "home.ev" in p.home.devices:
        same = data.life.zone[0] != N
        charge = np.zeros(n, np.float32)
        for d in range(data.life.case.days):
            if rng.random() < 0.56:
                a = d * DAY + int(rng.integers(0, 170))
                b = min(a + int(rng.integers(72, 240)), n)
                charge[a:b] = same[a:b] * 3500.0
        result["home.ev.charge"] = charge
        grid += charge
    if "home.pv" in p.home.devices:
        solar = np.minimum(data.exterior[:, 2] * rng.uniform(2, 5.6), 5000)
        result["home.pv.generation"] = solar
        grid -= solar
    if "home.battery" in p.home.devices:
        flow, soc = _storage(grid, data.life.calendar["price"].repeat(10), rng.uniform(3400.0, 8500.0))
        result.update({"home.battery.flow": flow, "home.battery.soc": soc})
        grid += flow
    result["home.meter.net"] = grid
    return result


@njit(cache=True)
def _storage(grid, tariff, capacity):
    energy = capacity * 0.5
    flow = np.empty(len(grid), np.float32)
    soc = np.empty_like(flow)
    for t in range(len(grid)):
        low = tariff[t] < 0.5
        if grid[t] < 0 or low:
            value = min(
                1100.0,
                max(-grid[t], 620.0 if low else 0.0),
                max(0.0, capacity * 0.92 - energy) * 60 / 0.92,
            )
            energy += value * 0.92 / 60
        else:
            value = (
                -min(1280.0, grid[t], max(0.0, energy - capacity * 0.12) * 60 * 0.93)
                if tariff[t] > 1.0
                else 0.0
            )
            energy += value / 0.93 / 60
        flow[t] = value
        soc[t] = 100 * energy / capacity
    return flow, soc


def solve(data: Loads, *, exchange=1.0):
    b = dwelling(data)
    history, out = _simulate(
        data.exterior,
        data.occupied,
        data.awake,
        data.life.zone,
        data.life.task,
        data.window,
        data.heat,
        np.column_stack([data[k] for k in DRIVERS]).astype(np.float32),
        opportunities(data.life),
        b.area,
        b.airflow * exchange,
        b.conductance * exchange,
        b.glazing,
        b.shell,
        b.tank,
        b.fridge,
        b.aspect,
        DOORS,
        data.life.members,
        initial_state(data.exterior),
    )
    if (
        not np.isfinite(history).all()
        or not np.isfinite(out).all()
        or np.any(history[:, :, VAPOUR : CO2 + 1] < 0)
    ):
        raise ValueError("unstable building state")
    return Building(data, history, out, electric(data, out))
