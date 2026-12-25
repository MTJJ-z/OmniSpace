"""Installation, transducer, device clock and delivery. Only received, anonymous packets leave this layer."""

from dataclasses import dataclass

import numpy as np
from homelearn.world.house import stream
from numba import njit

from .building import ACTOR, CO2, OUTPUTS, PM, TEMP, VAPOUR, VOC, Building
from .layout import BED, DAY, LIVING, ROOMS, edges, past


@dataclass(frozen=True)
class Probe:
    name: str
    link: str
    unit: str
    every: int
    heartbeat: int
    change: float
    error: float = 0.0
    precision: float = 1.0

    @property
    def device(self):
        return self.name.rsplit(".", 1)[0]


@dataclass(frozen=True)
class Radio:
    drop: float
    interval: float
    seconds: int
    backlog: int


# Stress assumptions, not estimates from a protocol or the UK-DALE dataset.
RADIO = {
    "battery": Radio(0.025, 12, 14, 0),
    "wifi": Radio(0.006, 27, 8, 2),
    "wired": Radio(0.0006, 170, 3, 12),
    "cloud": Radio(0.012, 15, 90, 8),
}
DTYPE = np.dtype([("received_s", "i4"), ("channel", "i2"), ("device_s", "i4"), ("value", "f4")])


def catalog(b: Building):
    """Positive inventory. There is deliberately no pass-through from arbitrary world signals."""
    d = b.loads
    seed = d.life.case.seed
    density = stream(seed, "coverage").beta(1.65, 1.72)

    def has(key, low, high):
        return stream(seed, "install/" + key).random() < low + (high - low) * density

    probes = []

    def add(name, link, unit, every=1, heartbeat=60, change=0.5, error=0.0, precision=1.0):
        probes.append(Probe(name, link, unit, every, heartbeat, change, error, precision))

    add("home.meter.net", "wired", "W", 2, 15, 75, 2.0)
    if has("home.water", 0.32, 0.88):
        add("home.water.flow", "wired", "L/min", 1, 35, 0.4, 0.04, 0.1)
    if has("outside", 0.62, 0.98):
        add("outside.station.temp", "cloud", "C", 10, 40, 0.6, 0.25, 0.1)
        add("outside.station.rh", "cloud", "%", 10, 40, 2.0, 0.9)
    for key in (
        "entry.contact.open",
        "entry.lock.locked",
        "entry.bell.ring",
        "kitchen.fridge.open",
        "bedroom.bed.occupied",
        "study.desk.occupied",
    ):
        if has(
            key, 0.62 if key.startswith("entry") else 0.045, 0.98 if key.startswith("entry") else 0.49
        ):
            add(key, "battery", "flag", 1, 180)
    if has("router", 0.43, 0.91):
        add("living.router.clients", "wifi", "count", 2, 20)
    for r, room in enumerate(ROOMS):
        central = r in (BED, LIVING)
        if has(room + ".pir", 0.39 if central else 0.14, 0.96 if central else 0.82):
            add(room + ".presence.motion", "battery", "flag", 1, 90)
        if has(room + ".window", 0.09, 0.69) and room != "entry":
            add(room + ".window.open", "battery", "flag", 1, 120)
        if has(room + ".light", 0.21, 0.91):
            add(room + ".light.on", "wifi", "flag", 1, 60)
        if has(room + ".climate", 0.63 if central else 0.17, 0.99 if central else 0.78):
            add(room + ".air.temp", "battery", "C", 2, 38, 0.4, 0.07, 0.1)
            add(room + ".air.rh", "battery", "%", 2, 38, 2.0, 0.38)
        if has(room + ".env", 0.13 if central else 0.02, 0.73 if central else 0.33):
            add(room + ".iaq.co2", "wifi", "ppm", 3, 30, 55, 7.0)
            add(room + ".iaq.pm25", "wifi", "ug/m3", 2, 30, 6.0, 1.1)
            add(room + ".iaq.voc", "wifi", "ppb", 3, 30, 15.0, 1.5)
    for key in sorted([*d.signals, *OUTPUTS]):
        if (
            key.endswith(".watts")
            and not key.endswith(("standby.watts", "light.watts"))
            and has(key, 0.12, 0.68)
        ):
            add(key, "wifi", "W", 1, 42, 10, 1.0)
        if key.endswith(".flow") and key != "home.water.flow" and has(key, 0.025, 0.39):
            add(key, "wired", "L/min", 1, 60, 0.35, 0.035, 0.1)
    for room in ("bedroom", "living"):
        if has(room + ".ac.state", 0.69, 0.97):
            add(room + ".ac.mode", "cloud", "mode", 1, 45)
            if room == "bedroom":
                add(room + ".ac.target", "cloud", "C", 1, 45)
    for k in ("kitchen.fridge.temp", "bath.water_heater.temp"):
        if has(k, 0.08, 0.66):
            add(k, "wifi", "C", 3, 42, 1.0, 0.15, 0.1)
    for name in b.electricity:
        if name != "home.meter.net" and has(name, 0.32, 0.88):
            if name.endswith(".soc"):
                add(name, "wifi", "%", 3, 30, 1.0, 0.12, 0.1)
            else:
                add(name, "wired", "W", 2, 30, 80, 1.0)
    if len({p.name for p in probes}) != len(probes):
        raise ValueError("duplicate channel")
    return tuple(sorted(probes, key=lambda p: p.name))


def motion(b, r):
    d = b.loads
    rng = stream(d.life.case.seed, f"motion/{r}")
    n = d.life.n
    # Each active body contributes. Stationary people are easy to miss and sleep does not
    # cancel a second person's motion. Unoccupied triggers remain possible.
    q = 1.0 - np.power(1.0 - rng.uniform(0.44, 0.86), d.active[:, r]) * np.power(
        1.0 - rng.uniform(0.002, 0.018), np.maximum(0, d.awake[:, r] - d.active[:, r])
    )
    q += (r == LIVING) * 0.043 * (d["living.vacuum.watts"] > 0)
    if stream(d.life.case.seed, "pet").random() < 0.27:
        q += 0.00091 if r == LIVING else 0.00019
    fire = rng.random(n) < q + 0.000018
    return past(fire, int(rng.integers(1, 4)))


def reading(b: Building, p: Probe):
    name = p.name
    d = b.loads
    if name in d.signals:
        return d[name]
    if name in b.electricity:
        return b.electricity[name]
    if name in OUTPUTS and OUTPUTS.index(name) != ACTOR:
        return b.op(OUTPUTS.index(name))
    room, _, feature = name.split(".")
    if room == "outside":
        return d.exterior[:, 0 if feature == "temp" else 1]
    r = ROOMS.index(room)
    if feature == "motion":
        return motion(b, r)
    climate = b.climate[:, r]
    if feature == "rh":
        c = climate[:, TEMP]
        sat = 216.7 * 6.112 * np.exp(17.62 * c / (243.12 + c)) / (273.15 + c)
        return climate[:, VAPOUR] * 100 / sat
    return climate[:, {"temp": TEMP, "pm25": PM, "co2": CO2, "voc": VOC}[feature]]


@njit(cache=True)
def _attempts(values, period, limit, threshold, phase, restored):
    times = np.empty(len(values), np.int32)
    count = 0
    last = 0.0
    last_t = -limit
    resync = False
    for t in range(len(values)):
        resync = resync or restored[t]
        if t % period != phase:
            continue
        if resync or abs(values[t] - last) >= threshold or t - last_t >= limit:
            times[count] = t
            count += 1
            last, last_t, resync = values[t], t, False
    return times[:count].copy()


def _outages(n, rng, mean_days, shared=False):
    times = np.zeros(n, np.bool_)
    for a in rng.integers(0, n, rng.poisson(n / (DAY * mean_days))):
        duration = int(min(3 * DAY, rng.lognormal(2.7 if shared else 3.7, 1.38))) + 1
        times[a : a + duration] = True
    return times


def _recovery(mask):
    # Map a disconnected minute to the next online minute. n means right censored.
    result = np.arange(len(mask), dtype=np.int32)
    starts, ends = edges(mask)
    for a, b in zip(starts, ends, strict=True):
        result[a:b] = b
    return result, starts, ends


def _measure(b, p):
    from scipy.signal import lfilter

    rng = stream(b.loads.life.case.seed, "measurement/" + p.name)
    x = reading(b, p)
    if p.unit == "flag" and p.name.endswith(".occupied"):
        # Pressure pads have release hysteresis and can miss a light or off-centre load.
        sensed = past(x, int(rng.integers(1, 5)))
        for a, z in zip(*edges(sensed), strict=True):
            if rng.random() < 0.071:
                sensed[a:z] = False
        return sensed.astype(np.float32)
    if p.error == 0:
        return x.astype(np.float32)
    sensor = np.asarray(x, np.float32)
    if ".air." in p.name or ".iaq." in p.name:
        factor = rng.uniform(0.35, 0.86)
        sensor, _ = lfilter([1 - factor], [1.0, -factor], sensor, zi=[factor * sensor[0]])
    bias = rng.normal(0, p.error * 1.8)
    measured = (sensor + bias + rng.normal(0, p.error, len(x))) / p.precision
    measured = np.rint(measured).astype(np.float32) * p.precision
    if p.unit == "%":
        return np.clip(measured, 0, 100)
    if p.name != "home.meter.net" and p.unit != "C":
        return np.maximum(0.0, measured)
    return measured


@dataclass
class Observations:
    probes: tuple[Probe, ...]
    packets: np.ndarray
    diagnostics: list[dict]

    def channels(self):
        return {p.name: i for i, p in enumerate(self.probes)}

    def visible(self, now_s):
        stop = np.searchsorted(self.packets["received_s"], now_s, side="right")
        return self.packets[:stop]


def _send(x, p, channel, seed, recovery, starts, ends):
    rng = stream(seed, "send/" + p.name)
    radio = RADIO[p.link]
    n = len(x)
    restored = np.zeros(n, bool)
    restored[ends[ends < n]] = True
    phase = int(rng.integers(0, p.every))
    t = _attempts(x, p.every, p.heartbeat, p.change, phase, restored)
    release = recovery[t]
    buffered = (release > t) & (release - t <= radio.backlog) & (release < n)
    outage = (release != t) & ~buffered
    radio_loss = ~outage & (rng.random(len(t)) < radio.drop)
    delay = rng.integers(1, radio.seconds + 1, len(t))
    receipt = release * 60 + delay
    pending = (receipt >= n * 60) & ~(radio_loss | outage)
    delivered = ~(radio_loss | outage | pending)
    u = t[delivered]
    result = np.empty(len(u), dtype=DTYPE)
    # The reported clock may drift. It is never a substitute for time of receipt.
    drift = stream(seed, "clock/" + p.link + "/" + p.device)
    offset = int(drift.integers(-19, 21))
    ppm = drift.normal(0, 3.8)
    result["device_s"] = np.rint(60.0 * u * (1 + ppm * 1e-6) + offset)
    result["received_s"] = receipt[delivered]
    result["value"] = x[u]
    result["channel"] = channel
    gaps = np.diff(np.sort(result["received_s"]))
    recovered = ends[ends < n]
    ix = np.searchsorted(u, recovered)
    success = ix < len(u)
    if len(u):
        next_u = u[ix.clip(max=len(u) - 1)]
        success &= (next_u - recovered <= p.every) & (recovery[next_u] == next_u)
    quality = dict(
        name=p.name,
        link=p.link,
        attempts=len(t),
        outage_lost=int(outage.sum()),
        radio_lost=int(radio_loss.sum()),
        pending=int(pending.sum()),
        received=len(u),
        buffered=int((delivered & buffered).sum()),
        gaps=len(gaps),
        long_gaps=int((gaps > p.heartbeat * 90).sum()),
        max_gap=int(gaps.max(initial=0)),
        disconnects=len(starts),
        restores=len(recovered),
        prompt=int(success.sum()),
        latency_sum=int((receipt[delivered] - u * 60).sum()),
    )
    return result, quality


def observe(b: Building):
    seed = b.loads.life.case.seed
    n = b.loads.life.n
    gateway = _outages(n, stream(seed, "gateway"), 18, True)
    probes = catalog(b)
    chunks = []
    logs = []
    last = None
    for i, p in enumerate(probes):
        if (p.link, p.device) != last:
            last = (p.link, p.device)
            local = _outages(n, stream(seed, "outage/" + p.link + "/" + p.device), RADIO[p.link].interval)
            recovery, starts, ends = _recovery(local | gateway)
        result, quality = _send(_measure(b, p), p, i, seed, recovery, starts, ends)
        chunks.append(result)
        logs.append(quality)
    packets = np.concatenate(chunks)
    packets = packets[np.argsort(packets["received_s"], kind="stable")]
    return Observations(probes, packets, logs)
