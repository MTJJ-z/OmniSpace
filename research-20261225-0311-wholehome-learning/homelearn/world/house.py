"""Object graph, addressable devices and slow household variation."""

from dataclasses import dataclass

import numpy as np

from homelearn.contracts import Home
from homelearn.runtime import seed_for

# Interior transfer follows adjacent rooms. "outside" is a weather boundary.
CONNECTIONS = {
    "entry": ("living", "outside"),
    "living": ("entry", "kitchen", "study", "bedroom", "bath", "balcony"),
    "bedroom": ("living", "bath"),
    "study": ("living",),
    "kitchen": ("living", "balcony"),
    "bath": ("living", "bedroom"),
    "balcony": ("living", "kitchen", "outside"),
}

EQUIPMENT = {
    "entry": ("lock", "bell", "contact", "camera_event"),
    "living": ("ac", "tv", "audio", "purifier", "ventilator", "vacuum", "router"),
    "study": ("computer", "console", "humidifier", "desk"),
    "bedroom": ("ac", "dehumidifier", "bed", "fan", "thermometer"),
    "kitchen": ("hob", "hood", "fridge", "oven", "rice", "dishwasher", "tap", "gas_alarm"),
    "bath": ("shower", "exhaust", "heater", "toilet", "tap", "water_heater", "leak"),
    "balcony": ("washer", "dryer", "rack"),
    "outside": ("station", "pollution"),
    "home": ("meter", "water", "tariff", "calendar", "occupancy", "gateway", "safety"),
}
EXTRAS = {"home.pv": 0.42, "home.battery": 0.27, "home.ev": 0.33, "home.robot_pet": 0.12}
ROOM_KIT = ("air", "presence", "light", "window", "curtain", "sound", "smoke", "outlet")
ARCHETYPES = ("constant", "linear", "threshold", "periodic", "interaction", "nonlinear")


@dataclass(frozen=True)
class Profile:
    """Private latent quantities. Never write these into telemetry or the feature registry."""

    home: Home
    start: int
    center: float
    amplitude: float
    inertia: float
    schedule: str
    guests: float
    economy: float
    budget: int
    cooling: float
    heating: float
    noise: float
    trait: str
    change: int
    shift: int
    consent: float
    fickle: int
    climate: str
    adult: str = "P1"


def stream(seed: int, domain: str):
    return np.random.default_rng(seed_for(seed, domain))


def sample_profile(key: str, seed: int, days: int) -> Profile:
    rng = stream(seed, "house")
    people = int(rng.choice([1, 2, 3, 4, 5], p=[0.24, 0.33, 0.23, 0.14, 0.06]))
    devices = [
        f"{room}.{device}"
        for room, items in EQUIPMENT.items()
        for device in items + (ROOM_KIT if room in CONNECTIONS else ())
    ]
    devices.extend(d for d, p in EXTRAS.items() if rng.random() < p)
    home = Home(
        key,
        people,
        int(38 + people * 15 + rng.uniform(0, 65)),
        int(rng.integers(1, 28)),
        str(rng.choice(list("NSEW"))),
        tuple(devices),
    )
    name = str(rng.choice(["hot", "mixed", "cold", "mild"]))
    center, spread = {"hot": (24, 8), "mixed": (16, 15), "cold": (10, 19), "mild": (18, 9)}[name]

    def break_day(p):
        return int(rng.uniform(0.34, 0.78) * days) if rng.random() < p else -1

    return Profile(
        home,
        int(rng.integers(0, 365)),
        center + rng.normal(0, 1.4),
        spread + rng.normal(0, 0.8),
        rng.uniform(0.943, 0.984),
        str(rng.choice(["office", "remote", "hybrid", "late", "retired"])),
        rng.uniform(0.02, 0.24),
        rng.beta(1.4, 1.6),
        int(rng.integers(90, 480)),
        rng.uniform(22, 27.5),
        rng.uniform(19.5, 24),
        rng.choice([0.12, 0.45, 1.05]).item(),
        str(rng.choice(ARCHETYPES)),
        break_day(0.62),
        int(rng.choice([-3, -2, 2, 3])),
        rng.uniform(0.22, 0.97),
        break_day(0.36),
        name,
    )
