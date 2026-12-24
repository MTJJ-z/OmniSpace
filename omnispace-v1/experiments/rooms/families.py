"""A controlled synthetic observation study. No control actions or human labels."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from omni import room_channels as spec

from .inputs import Reports, Rows

SEEDS = (2423, 3803, 5527, 7307, 8641)
PILOT = (1499, 1877)
GALLERY = 10631
TRAIN = ("fit", "calibrate")
VALID = ("valid_time", "valid_new")
TEST = ("test_time", "test_new")
ALL = TRAIN + VALID + TEST
SEASONS = ("winter", "spring", "summer", "autumn")
HEATING_W, DRY_W = 1580, 492


@dataclass(frozen=True)
class Design:
    participants: int = 384
    calibration: int = 128
    review: int = 192
    nights: int = 7
    steps: int = 520
    batch: int = 128

    def __post_init__(self):
        if (
            not 0 < self.review <= self.participants
            or self.calibration < 1
            or not 1 <= self.nights <= 28
        ):
            raise ValueError("无效的家庭或日期分组")

    @classmethod
    def pilot(cls):
        return cls(48, 16, 24, 4, 90, 96)

    def year(self, part):
        return (0, 1, 2, 2, 3, 3)[ALL.index(part)]

    def cohort(self, part):
        # Familiar households recur at later dates. Calibration, new validation
        # and new test households never participate in another panel.
        a, b, c = self.participants, self.calibration, self.review
        start, size = {
            "fit": (0, a),
            "calibrate": (a, b),
            "valid_time": (0, c),
            "test_time": (a - c, c),
            "valid_new": (a + b, c),
            "test_new": (a + b + c, c),
        }[part]
        return np.arange(start, start + size, dtype=np.int32)

    def days(self, part):
        first = self.year(part) * 365
        return (
            (first + np.array([14, 104, 196, 288])[:, None] + np.arange(self.nights)[None, :])
            .ravel()
            .astype(np.int32)
        )

    def check(self):
        ids = {p: set(self.cohort(p)) for p in ALL}
        for p in ("calibrate", "valid_new", "test_new"):
            assert not ids[p].intersection(set().union(*(ids[q] for q in ALL if q != p)))
        assert all(ids[p] <= ids["fit"] for p in ("valid_time", "test_time"))
        for a, b in zip((TRAIN[:1], TRAIN[1:], VALID), (TRAIN[1:], VALID, TEST), strict=True):
            end = max(self.days(p)[-1] for p in a)
            start = min(self.days(p)[0] for p in b)
            assert end + 2 < start  # includes outcomes resolved after midnight


@dataclass(frozen=True)
class Outcomes(Rows):
    actual: np.ndarray
    verified: np.ndarray
    home: np.ndarray
    day: np.ndarray
    season: np.ndarray
    rare: np.ndarray
    neighbour: np.ndarray

    def check(self):
        super().check()
        shape = (len(self), len(spec.TASKS))
        if self.actual.shape != shape or self.actual.dtype != "uint8" or (self.actual > 1).any():
            raise ValueError("状态标签格式错误")
        if self.verified.shape != shape or self.verified.dtype != bool:
            raise ValueError("缺测标识错误")

    def labels(self):
        # Never use unverified observations as negative examples.
        return np.where(self.verified, self.actual, np.nan).astype("float32")


def stream(seed, part, axis):
    return np.random.default_rng(np.random.SeedSequence((seed, ALL.index(part), axis, 33)))


def sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -30, 30)))


@dataclass(frozen=True)
class Homes:
    layout: np.ndarray
    installation: np.ndarray
    comfort: np.ndarray
    routine: np.ndarray
    build: np.ndarray
    climate: np.ndarray


def traits(seed, ids):
    # Family-specific streams keep the same traits over multiple study years.
    z = np.array([np.random.default_rng([seed, 771, int(i)]).normal(size=8) for i in ids])
    layout = (z[:, :4] > 0).astype("uint8") @ np.array([1, 2, 4, 8], dtype=np.uint8)
    addr = np.array(
        [np.random.default_rng([seed, 202, int(i)]).integers(0, spec.ADDRESSES) for i in ids],
        dtype=np.uint8,
    )
    return Homes(layout, addr, z[:, 4], z[:, 5], z[:, 6], z[:, 7])


@dataclass(frozen=True)
class Episodes:
    values: np.ndarray
    base: np.ndarray
    home: np.ndarray
    day: np.ndarray
    season: np.ndarray
    guest: np.ndarray
    neighbour: np.ndarray
    layout: np.ndarray
    installation: np.ndarray
    return_chance: np.ndarray


def environment(seed, design, part, age):
    rng = stream(seed, part, 1)
    ids = design.cohort(part)
    homes = traits(seed, ids)
    dates = design.days(part)
    row = np.repeat(np.arange(len(ids)), len(dates))
    day = np.tile(dates, len(ids))
    season = np.tile(np.repeat(np.arange(4, dtype=np.uint8), design.nights), len(ids))
    n = len(day)
    weekend = day % 7 >= 5
    hour = rng.integers(19, 24, n)
    routine = homes.routine[row]
    comfort = homes.comfort[row]
    outside = np.clip(
        np.array([5, 14, 27, 16])[season] + homes.climate[row] * 4 + rng.normal(0, 3.6, n), -13, 37
    )
    cold = (16 - outside) / 12
    guest = rng.random(n) < sigmoid(-2.86 + 0.43 * weekend + 0.33 * routine)
    watching = rng.random(n) < sigmoid(1.06 + 0.54 * weekend - 0.26 * (hour - 21))
    playing_from = -rng.integers(0, 800, n)
    # The second bathroom is often used instead. A simultaneous second bather
    # becomes more likely on guest nights. This tag is never a network feature.
    primary = rng.integers(0, 2, n)
    once = rng.random(n) < sigmoid(1.06 + 0.23 * routine + 0.24 * guest)
    dual = rng.random(n) < np.where(guest, 0.79, 0.075)
    run = (once[:, None] & (primary[:, None] == np.arange(2))) | dual[:, None]
    began = -rng.integers(10, 1880, (n, 2))
    duration = np.clip(rng.lognormal(6.68, 0.37, (n, 2)) + guest[:, None] * 180, 260, 1800)
    end = began + duration
    on_chance = sigmoid(
        -0.26
        + 1.74 * cold[:, None]
        + 0.61 * comfort[:, None]
        + 0.38 * guest[:, None]
        + rng.normal(0, 0.39, (n, 2))
    )
    wants = run & (rng.random((n, 2)) < on_chance)
    kept = sigmoid(
        -1.9
        + 0.83 * watching[:, None]
        + 0.58 * routine[:, None]
        + 0.8 * guest[:, None]
        + 0.32 * weekend[:, None]
    )
    extends = rng.random((n, 2)) < kept
    tail = rng.exponential(125, (n, 2)) + extends * rng.exponential(2480, (n, 2))
    until = end + tail
    # Independent preheat without a shower and occasional room reuse, to avoid
    # reducing this task to the presence of a single flow channel.
    pre = rng.random((n, 2)) < sigmoid(-3.28 + 1.25 * cold[:, None] + 0.46 * comfort[:, None])
    pre_start = -rng.integers(1, 1000, (n, 2))
    pre_end = pre_start + rng.exponential(1360, (n, 2))
    air = np.clip(
        21.8
        + 0.24 * (outside[:, None] - 14)
        + 1.4 * homes.build[row, None]
        + rng.normal(0, 1.45, (n, 2)),
        9,
        33,
    )
    base_rh = 50 + 0.36 * (outside[:, None] - 15) + rng.normal(0, 4.5, (n, 2))

    def heating(t):
        return (wants & (began - 120 <= t) & (until >= t)) | (pre & (pre_start <= t) & (pre_end >= t))

    source = np.zeros((n, spec.COUNT, spec.FRAMES), np.float32)
    for i, checkpoint in enumerate(spec.OFFSETS):
        observed = checkpoint - age[..., i].astype("int32")

        def when(name, observed=observed):
            j = spec.BATH.index(name)
            return observed[:, [j, j + spec.WIDTH]]

        def present(t):
            return run & (began - 65 <= t) & (end + 110 >= t)

        def residual(t):
            return run * np.clip((t - began) / 445, 0, 1) * np.exp(np.minimum(0, end - t) / 915)

        live = watching & (playing_from <= observed[:, spec.ROLES.index("playing")])
        screen = watching & (playing_from <= observed[:, spec.ROLES.index("living_occupied")])
        lounge = rng.random(n) < np.where(screen, 0.94, 0.3)
        occupied = present(when("bath_occupied")) | (rng.random((n, 2)) < 0.08)
        water_time = when("water")
        shower = run & (began <= water_time) & (end >= water_time)
        flow = (shower & (rng.random((n, 2)) < 0.88)) | (rng.random((n, 2)) < 0.045)
        temp = air + residual(when("temperature")) * 1.63 + rng.normal(0, 0.31, (n, 2))
        humidity = base_rh + 38 * residual(when("humidity")) + rng.normal(0, 2.05, (n, 2))

        # One physical instant per actuator group and its power reading. Do
        # not attach a timestamp to what will happen at the later checkpoint.
        sampled = when("heating")
        heat = heating(sampled)
        active = present(sampled)
        steam = residual(sampled)
        fan = rng.random((n, 2)) < (0.085 + 0.45 * steam + 0.16 * active)
        dry = rng.random((n, 2)) < (0.055 + 0.28 * steam * ~active)
        lamp = rng.random((n, 2)) < (0.14 + 0.81 * active)
        watts = heat * HEATING_W + fan * 31 + dry * DRY_W + lamp * 8 + rng.uniform(0, 6, (n, 2))
        fields = {
            "heating": heat,
            "vent": fan,
            "drying": dry,
            "light": lamp,
            "power": watts,
            "temperature": temp,
            "humidity": np.clip(humidity, 0, 100),
            "bath_occupied": occupied,
            "water": flow,
        }
        channels = np.stack([fields[k] for k in spec.BATH], axis=2)
        source[:, : 2 * spec.WIDTH, i] = channels.reshape(n, -1)
        shared = {
            "playing": live,
            "living_occupied": lounge,
            "outside": outside,
            "late": hour,
            "weekend": weekend,
        }
        source[:, 2 * spec.WIDTH :, i] = np.stack([shared[k] for k in spec.SHARED], axis=1)
    base = np.stack([heating(t)[:, 0] for t in spec.HORIZONS], axis=1)
    chance = sigmoid(
        -1.55
        + 0.55 * cold
        + 0.36 * comfort
        + 0.56 * guest
        + 0.29 * routine
        - 0.4 * (hour - 21)
        + 0.41 * run[:, 1]
    )
    return Episodes(
        source,
        base,
        ids[row],
        day,
        season,
        guest,
        run[:, 1],
        homes.layout[row],
        homes.installation[row],
        chance,
    )


def generate(seed, design: Design, part: str, *, after=None):
    """Generate matched measurements, then the quiet branch's future only.

    Nothing from the outcome stream (after) is ever fed back to reports.
    """
    design.check()
    n = len(design.cohort(part)) * len(design.days(part))
    shape = (n, spec.COUNT, spec.FRAMES)
    rng = stream(seed, part, 2)
    age = rng.integers(3, 43, size=shape, dtype=np.uint8)
    lag = rng.integers(1, 4, size=shape, dtype=np.uint8)
    quality = np.zeros(shape, np.uint8)
    r = rng.uniform(size=shape)
    age[r < 0.039] = 135
    lag[(r >= 0.039) & (r < 0.081)] = 65  # still invisible at the decision cutoff
    quality[(r >= 0.081) & (r < 0.105)] = spec.CONFLICT
    quality[(r >= 0.105) & (r < 0.116)] = spec.INVALID
    quality[(r >= 0.116) & (r < 0.137)] = spec.MISSING
    quality[rng.random((n, spec.COUNT)) < 0.05] = spec.OFFLINE
    # Time and day-of-week are known locally even if all sensors fail.
    for k in ("late", "weekend"):
        j = spec.ROLES.index(k)
        age[:, j] = lag[:, j] = 0
        quality[:, j] = spec.OK
    edit = rng.choice(len(spec.SCENES), size=n, p=(0.5, 0.16, 0.16, 0.11, 0.07)).astype("uint8")
    for start in (0, spec.WIDTH):
        for role in (*spec.KITS[0], *spec.KITS[1]):
            age[:, start + spec.BATH.index(role)] = age[:, start + spec.TARGET]
    e = environment(seed, design, part, age)
    reports = Reports(e.values, age, lag, quality, e.installation, e.layout, edit)
    reports.check()
    # A later session may occur even if this episode ended already.
    future = stream(seed if after is None else after, part, 5)
    more = future.random(n) < e.return_chance
    begins = future.integers(48, 8000, n)
    ends = begins + np.clip(future.exponential(1460, n), 240, 6700)
    grid = np.array(spec.HORIZONS)
    follow = more[:, None] & (grid >= begins[:, None]) & (grid < ends[:, None])
    truth = (e.base | follow).astype("uint8")
    # A distinct reference recorder tags the same actual branch for scoring.
    # It too can be missing. It is not available to the prediction network.
    unlabeled = 0.04 + np.arange(len(grid)) * 0.012 + 0.02 * e.guest[:, None]
    verified = future.random(truth.shape) > unlabeled
    out = Outcomes(truth, verified, e.home, e.day, e.season, e.guest, e.neighbour)
    out.check()
    return reports, out
