"""Time use and exogenous inputs. Neither the controller nor its learner can see the future arrays."""

from dataclasses import dataclass

import numpy as np
from scipy.signal import lfilter

from homelearn.contracts import DAY
from homelearn.world.house import Profile, stream


def lagged(x, persistence, initial=None):
    x = np.asarray(x, dtype=float)
    y, _ = lfilter(
        [1 - persistence],
        [1, -persistence],
        x,
        zi=[persistence * (x[0] if initial is None else initial)],
    )
    return y


def run_for(pulse, slots):
    """Causal finite duty cycle."""
    ones = np.cumsum(pulse, dtype=np.int32)
    result = ones.copy()
    result[slots:] -= ones[:-slots]
    return result > 0


def days_on(rng, n, rate, stay=0.56):
    # A multiday trip is one event. It also changes meal and appliance use.
    start = rng.random(n) < rate
    for i in np.where(start)[0]:
        start[i : i + min(11, rng.geometric(1 - stay))] = True
    return start


@dataclass
class Context:
    n: int
    day: np.ndarray
    slot: np.ndarray
    anchor: np.ndarray
    rooms: dict
    data: dict

    def __getitem__(self, name):
        return self.data[name]


def calendar(p: Profile, seed: int, days: int, alternate: bool) -> Context:
    rng = stream(seed, "calendar")
    day, slot = map(lambda a: a.astype("i4"), np.divmod(np.arange(days * DAY), DAY))
    n = len(day)
    ordinal = p.start + np.arange(days)
    dow = (ordinal + 2) % 7
    holiday = np.isin(
        ordinal % 365, [0, 30, 31, 32, 33, 34, 120, 121, 122, 273, 274, 275, 276, 277, 278, 279]
    )
    rest = (dow >= 5) | holiday
    away = days_on(rng, days, 0.025 if not alternate else 0.038)
    remote = (
        rng.random(days)
        < {"remote": 0.91, "retired": 1, "office": 0.03, "hybrid": 0.45, "late": 0.1}[p.schedule]
    )
    work = ~rest & ~remote
    # A day has a single evening bedroom entry, even when someone else is already there.
    late = p.schedule == "late"
    leave = np.clip(rng.normal(49 + late * 10, 3, days).round(), 41, 66).astype(int)
    back = np.clip(rng.normal(106 + late * 9, 5, days).round(), 94, 122).astype(int)
    outing = (rng.random(days) < 0.36) & ~work
    errands = outing[day] & (slot >= 64) & (slot < 96)
    primary = ~(away[day] | errands | (work[day] & (slot >= leave[day]) & (slot < back[day])))
    dinner = np.maximum(np.where(work, back, 99), rng.integers(100, 113, days))
    entry = np.clip(dinner + rng.integers(2, 11, days), 99, 124)
    anchor = entry + np.arange(days) * DAY
    visitor = days_on(rng, days, p.guests * (1.15 if alternate else 0.8), 0.26) & ~away
    guests = (visitor * rng.integers(1, 4, days))[day] * ((slot >= 98) & (slot < 133))
    residents = primary.astype("i2")
    for person in range(1, p.home.people):
        busy = (rng.random(days) < 0.77) & ~rest
        home = ~(
            away[day] | (busy[day] & (slot >= 46 + person) & (slot < rng.integers(93, 117, days)[day]))
        )
        residents += home
    everyone = residents + guests
    wake = np.clip(40 + rest * 6 + late * 4 + rng.integers(-3, 4, days), 32, 58)
    sleeping = primary & ((slot < wake[day]) | (slot >= rng.integers(134, 145, days)[day]))
    exercise = (rng.random(days) < 0.27) & ~away
    gaming = (rng.random(days) < 0.44) & ~away
    gaming_now = gaming[day] & (slot >= entry[day] + 3) & (slot < 135) & ~sleeping
    shower = primary & (slot >= entry[day] + 9) & (slot < entry[day] + rng.integers(10, 14, days)[day])
    meal = (
        (rng.random(days) < 0.78)[day]
        & (everyone > 0)
        & (
            ((slot >= dinner[day]) & (slot < dinner[day] + 5))
            | ((slot >= wake[day] + 2) & (slot < wake[day] + 4))
            | ((slot >= 68) & (slot < 72))
        )
    )
    focus = primary & ~sleeping & ((remote[day] & (slot >= 54) & (slot < 99) & ~rest[day]) | gaming_now)
    # P1 location signals are observed as a zone beacon. Other occupants have no individual identifiers.
    zones = np.select(
        [
            ~primary,
            slot == entry[day],
            sleeping,
            shower,
            (slot == wake[day]),
            focus,
            meal,
            (slot >= entry[day]) & (guests == 0),
            (slot == back[day]) & work[day],
            (slot == 88) & rest[day],
        ],
        [
            "outside",
            "bedroom",
            "bedroom",
            "bath",
            "bath",
            "study",
            "kitchen",
            "bedroom",
            "entry",
            "balcony",
        ],
        default="living",
    )
    names = ["outside", "bedroom", "bath", "study", "kitchen", "entry", "balcony", "living"]
    code = np.zeros(n, dtype=np.int8)
    for j, name in enumerate(names):
        code[zones == name] = j
    rooms = {name: (zones == name).astype("i2") for name in names[1:]}
    others = everyone - primary
    for person in range(1, p.home.people + 3):
        r = rng.random((n + 2) // 3).repeat(3)[:n]
        destination = np.select(
            [
                ((slot < 38) | (slot >= 137)) & (person < p.home.people),
                meal & (r < 0.48),
                r < 0.06,
                r < 0.11,
                r < 0.16,
                r < 0.26,
                r < 0.32,
            ],
            [1, 4, 2, 5, 6, 3, 1],
            default=7,
        )
        for j, name in enumerate(names[1:], 1):
            rooms[name] += (person <= others) & (destination == j)
    price = np.select(
        [(slot < 40) | (slot >= 138), ((slot >= 102) & (slot < 126)) | ((slot >= 60) & (slot < 78))],
        [0.32, 1.18],
        default=0.68,
    )
    return Context(
        n,
        day,
        slot,
        anchor,
        rooms,
        {
            "day_of_year": ordinal[day] % 365,
            "weekday": dow[day],
            "holiday": holiday[day],
            "workday": ~rest[day],
            "remote": (remote & ~rest & ~away)[day],
            "trip": away[day],
            "residents": residents,
            "guests": guests,
            "people": everyone,
            "p1": code,
            "sleep": sleeping,
            "exercise": exercise[day] & (slot >= entry[day] - 2) & (slot < entry[day] + 4) & primary,
            "cooking": meal,
            "shower": shower,
            "gaming": gaming_now & (code == 3),
            "price": price,
        },
    )


def weather(c: Context, p: Profile, seed: int, alternate: bool):
    rng = stream(seed, "weather")
    season = np.cos((c["day_of_year"] - 204) * 2 * np.pi / 365)
    hours = c.slot / 6
    midday = np.maximum(0, np.cos(np.pi * (hours - 12.5) / (12 + 3 * season)))
    n = c.n

    def process(memory):
        return lagged(rng.normal(0, 1, n), memory, 0) * np.sqrt((1 + memory) / (1 - memory))

    front = process(0.997)
    dry = process(0.982)
    if alternate:
        # Unseen generating mechanism: skewed heat waves and abrupt changes in weather fronts.
        front = 0.53 * front + 1.27 * np.tanh(process(0.998) * 1.7) + 0.54 * (front.clip(0) ** 2 - 0.5)
    clouds = np.clip(0.42 - 0.17 * dry + 0.14 * process(0.96), 0, 1)
    temp = (
        p.center
        + p.amplitude * season
        + front * 2.9
        + (4.1 - 2 * clouds) * np.cos(np.pi * (hours - 15) / 12)
        + 0.2 * dry
    )
    rh = np.clip(66 - 14 * dry - 10 * midday, 18, 99)
    rain = np.maximum(0, (clouds - 0.67) * 32)
    wind = np.clip(3 + 1.1 * process(0.977) + 0.12 * rain, 0, 26)
    sun = midday * (880 + 160 * season) * (1 - 0.77 * clouds)
    pm = np.clip(32 + 19 * process(0.99) - 0.6 * rain - 3 * wind, 2, 250)
    c.data.update(
        temp=temp,
        rh=rh,
        rain=rain,
        wind=wind,
        sun=sun,
        pm=pm,
        pressure=1014 - 5 * front + process(0.996) * 4,
        season=season,
    )
