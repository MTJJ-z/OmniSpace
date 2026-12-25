"""Read-only adapters for a matched old/new comparison. No observation layer receives these views."""

from dataclasses import dataclass

import numpy as np
from homelearn.contracts import Mode
from realism.climate import month, station
from realism.datasets import YEAR, evaluation
from realism.world import generate

from .building import ACTOR, FAN_W, FRIDGE_W, MODE, SET, TANK_W, TEMP, Building
from .layout import BATH, BED, DAY, LIVING, SLEEP, Case, edges, rises
from .sensors import motion


@dataclass
class Panel:
    case: Case
    step: int
    members: int
    months: np.ndarray
    weekday: np.ndarray
    outside: np.ndarray
    mode: np.ndarray
    target: np.ndarray
    actor: np.ndarray
    temperature: np.ndarray
    primary: np.ndarray
    sleeping: np.ndarray
    in_room: np.ndarray
    pir: np.ndarray
    live_present: np.ndarray
    live_pir: np.ndarray
    tv: np.ndarray
    shower: np.ndarray
    bath_occupied: np.ndarray
    heater: np.ndarray
    washer: np.ndarray
    wash_water: np.ndarray
    compressor: np.ndarray
    door: np.ndarray
    lock: np.ndarray
    bell: np.ndarray
    hob: np.ndarray
    lamp: np.ndarray
    total_present: np.ndarray
    fridge_open: np.ndarray
    fan: np.ndarray
    net: np.ndarray


def minute_panel(b: Building):
    loads = b.loads
    life = loads.life
    c = life.calendar
    return Panel(
        life.case,
        1,
        life.members,
        month(c["day_of_year"][::144]),
        c["weekday"][::144],
        loads.exterior[:, 0],
        b.op(MODE),
        b.op(SET),
        b.op(ACTOR),
        b.climate[:, BED, TEMP],
        life.zone[0] == BED,
        life.task[0] == SLEEP,
        loads.occupied[:, BED],
        motion(b, BED),
        loads.occupied[:, LIVING] > 0,
        motion(b, LIVING),
        loads["living.tv.watts"] > 0,
        loads["bath.shower.flow"],
        loads.occupied[:, BATH] > 0,
        b.op(TANK_W),
        loads["balcony.washer.watts"],
        loads["balcony.washer.flow"],
        b.op(FRIDGE_W) > 0,
        loads["entry.contact.open"],
        loads["entry.lock.locked"],
        loads["entry.bell.ring"],
        loads["kitchen.hob.watts"],
        loads["bath.light.on"],
        loads.occupied.sum(axis=1, dtype=np.int8),
        loads["kitchen.fridge.open"],
        b.op(FAN_W) > 0,
        b.electricity["home.meter.net"],
    )


def prior_panel(case: Case):
    if case.group != "paired":
        raise ValueError("baseline only for the paired panel")
    i = next(i for i in evaluation() if YEAR.key(i) == case.key)
    if YEAR.seed_at(i) != case.seed or YEAR.days != case.days:
        raise ValueError("upstream household mismatch")
    w = generate(YEAR, i, "revised")
    s = w.signals
    actor = np.zeros(s.n, dtype=np.int8)
    for e in w.commands:
        if e.attribute == "mode" and e.value != Mode.OFF:
            actor[e.tick] = 1 if e.member == "P1" else 2
    from homelearn.world.house import sample_profile

    m = sample_profile(case.key, case.seed, case.days).home.people
    return Panel(
        case,
        10,
        m,
        month(s["home.calendar.day_of_year"][::144]),
        s["home.calendar.weekday"][::144],
        s["outside.station.temp"],
        s["bedroom.ac.mode"],
        s["bedroom.ac.target"],
        actor,
        s["bedroom.air.temp"],
        s["home.occupancy.p1"] == 1,
        s["home.occupancy.sleep"],
        s["bedroom.presence.count"],
        s["bedroom.presence.motion"],
        s["living.presence.count"] > 0,
        s["living.presence.motion"],
        s["living.tv.on"],
        s["bath.shower.litres"] / 10,
        s["bath.presence.count"] > 0,
        s["bath.water_heater.watts"],
        s["balcony.washer.watts"],
        s["balcony.washer.litres"] / 10,
        s["kitchen.fridge.compressor"],
        s["entry.contact.open"],
        s["entry.lock.locked"],
        s["entry.bell.ring"],
        s["kitchen.hob.watts"],
        s["bath.light.on"],
        s["home.occupancy.people"],
        s["kitchen.fridge.open"],
        s["bedroom.fan.on"],
        s["home.meter.net"],
    )


def clock(p: Panel):
    """From each day's first true entry. Device already on and other residents intervening are excluded."""
    width = DAY // p.step
    y = p.actor == 1
    day_starts = y.reshape(-1, width).sum(axis=1)
    entries = np.zeros(len(y), bool)
    entries[rises(p.primary)] = True
    lo, hi = 990 // p.step, 1240 // p.step
    window = entries.reshape(-1, width)[:, lo : hi + 1]
    first = window.argmax(axis=1) + lo + np.arange(p.case.days) * width
    has = window.any(axis=1)
    available = has & (p.mode[first - 1] == 0)
    until = first + 30 // p.step
    t = first[:, None] + np.arange(30 // p.step + 1)
    watched = p.actor[t]
    score = available & (watched.max(axis=1) < 2) & ((watched > 0).sum(axis=1) <= 1)
    hit = (watched == 1).any(axis=1) & score
    zero = score & ~hit
    later = np.zeros(len(y), bool)
    on = rises(y)
    later[on] = on > until[on // width]
    later = zero & later.reshape(-1, width).any(axis=1)
    settings = first + (watched == 1).argmax(axis=1)
    mode = np.where(hit, p.mode[settings], 0)
    return dict(
        day=np.arange(len(first)),
        entries=entries.reshape(-1, width).sum(axis=1),
        first=np.where(has, first * p.step, -1),
        scorable=score,
        hit=hit,
        mode=mode,
        target=np.where(hit, p.target[settings], 0),
        late=later,
        starts=day_starts,
        door=p.door.reshape(-1, width).sum(axis=1),
        temp=np.where(has, p.temperature[first], np.nan),
        status=np.select([~has, ~available, ~score, hit], [0, 1, 2, 4], default=3),
    )


def longest(mask):
    a, b = edges(mask)
    return int((b - a).max(initial=0))


def ongoing(panel):
    # [16:30, 02:00) over complete evenings. Overnight episodes stay in their starting evening.
    p = panel
    d = p.step
    n = p.case.days
    stride = DAY // d
    nights = np.arange(n - 1) * stride
    shower = p.shower > 0
    start = np.zeros(len(shower), bool)
    start[rises(shower)] = True
    csum = np.r_[0, np.cumsum(start)]
    counts = csum[nights + (DAY + 120) // d] - csum[nights + 990 // d]
    midnight = nights + stride
    asleep = p.sleeping & (p.in_room > 1) & p.primary
    a, b = edges(shower)
    complete = (a > 0) & (b < len(start))
    a, b = a[complete], b[complete]
    tail = (p.heater[b] > 0) & ~shower[b]
    g, f = edges(p.lamp & ~p.bath_occupied)
    s, z = edges(p.live_present & ~p.live_pir)
    water = np.r_[0.0, np.cumsum(p.shower, dtype=float)] * d
    return dict(
        nights=n - 1,
        shower_nights=int((counts > 0).sum()),
        several_showers=int((counts >= 2).sum()),
        cross_tv=int((p.tv[midnight - 10 // d] & p.tv[midnight]).sum()),
        shower_cycles=len(a),
        shower_tail=int(tail.sum()),
        shower_l=float(p.shower.sum() * d),
        shower_time=int((b - a).sum() * d),
        shower_volume=float((water[b] - water[a]).sum()),
        empty_light_30=int(((f - g) * d >= 30).sum()),
        room_silent_60=int(((z - s) * d >= 60).sum()),
        room_silent_minutes=int((p.live_present & ~p.live_pir).sum() * d),
        living_minutes=int(p.live_present.sum() * d),
        quiet_longest=longest(p.live_present & ~p.live_pir) * d,
        sharing=int(asleep.sum() * d),
        motion_shared=int((asleep & p.pir).sum() * d),
        empty_rises=int((~p.live_present[rises(p.live_pir)]).sum()),
        motion_rises=len(rises(p.live_pir)),
        closed_unlocked_minutes=int((~p.door & ~p.lock).sum() * d),
        net_kwh=float(p.net.sum(dtype=float) * d / 60000),
    )


def cycles(p: Panel):
    a, b = edges(p.washer > 0)
    valid = (a > 0) & (b < len(p.washer))
    a, b = a[valid], b[valid]
    meter = np.r_[0, np.cumsum(p.washer, dtype=float)] * p.step / 60000
    water = np.r_[0, np.cumsum(p.wash_water, dtype=float)] * p.step
    energy = meter[b] - meter[a]
    flat = sum(np.ptp(p.washer[t:e]) == 0 for t, e in zip(a, b, strict=True))
    # Are compressor starts concentrated at a fixed clock phase? No inference from mean cycle length.
    times = rises(p.compressor)
    times = times[times > 0] * p.step
    phase = np.exp(2j * np.pi * times / 40)
    return dict(
        washes=len(a),
        flat=int(flat),
        wash_kwh=float(energy.sum()),
        wash_l=float((water[b] - water[a]).sum()),
        wash_half=int((energy < 0.5).sum()),
        wash_one=int((energy < 1.0).sum()),
        wash_minutes=int((b - a).sum() * p.step),
        fridge_starts=len(times),
        phase_strength=float(abs(phase.mean())) if len(times) else None,
        phase_real=float(phase.real.sum()),
        phase_imag=float(phase.imag.sum()),
    )


def night_stats(p: Panel):
    # Same onset/wake inclusion limits and free-day convention as the earlier study.
    t, u = edges(p.sleeping)
    n = len(p.sleeping) * p.step
    t, u = t * p.step, u * p.step
    d = (t - 240) // DAY
    good = (
        (t > 0)
        & (u < n)
        & ((t % DAY >= 1020) | (t % DAY < 240))
        & (d >= 0)
        & (u - t >= 180)
        & (u - t <= 780)
    )
    good &= (u >= (d + 1) * DAY + 240) & (u < (d + 1) * DAY + 720)
    d = d[good]
    t, u = t[good], u[good]
    use = np.isin(p.months[d], [4, 5, 6, 7])
    base = (d + 1) * DAY
    free = np.isin(p.weekday[d], [4, 5])
    result = {}
    for name, mask in (("work", ~free), ("free", free)):
        take = mask & use
        result[name + "_sleep"] = float((t - base)[take].mean()) if take.sum() >= 2 else None
        result[name + "_wake"] = float((u - base)[take].mean()) if take.sum() >= 2 else None
    if None not in result.values():
        result["sjl"] = (
            result["free_sleep"] + result["free_wake"] - result["work_sleep"] - result["work_wake"]
        ) / 2
    return result


def ac_stats(p: Panel, daily):
    d = p.step
    a = p.actor
    u = daily
    width = DAY // d
    cold = np.isin(p.months, [12, 1, 2])
    valid = p.mode == 1
    band = (p.target >= 24) & (p.target <= 28)
    live = u["starts"] > 0
    same = [(u["mode"] == x) for x in [1, 2]]

    def five(mask):
        return np.lib.stride_tricks.sliding_window_view(mask, 5).all(axis=1)

    exactly = five(u["hit"]) & (five(same[0]) | five(same[1]))
    end = np.flatnonzero(exactly) + 4
    first = len(end) > 0
    follow = False
    again = False
    full = False
    if first:
        at = end[0]
        ix = np.arange(at + 1, min(at + 31, len(live)))
        mask = (
            u["scorable"][ix]
            & (np.abs(u["temp"][ix] - u["temp"][at]) <= 2)
            & (np.abs((u["first"][ix] % DAY) - (u["first"][at] % DAY)) <= 90)
        )
        if np.any(mask):
            later = ix[mask][0]
            follow = True
            again = u["hit"][later]
            full = (
                again
                and u["mode"][later] == u["mode"][at]
                and abs(u["target"][later] - np.median(u["target"][at - 4 : at + 1])) <= 1
            )
    zero = u["scorable"] & ~u["hit"]
    return dict(
        ac_hours=float((p.mode > 0).sum() * d / 60),
        winter_c=float(p.temperature.reshape(-1, width)[cold].mean(dtype=float)) if cold.any() else None,
        heat_h=float((p.mode.reshape(-1, width)[cold] == 2).sum() * d / 60 / cold.sum())
        if cold.any()
        else None,
        cooling_minutes=int(valid.sum() * d),
        comfort_minutes=int((band & valid).sum() * d),
        peak_c=float(p.temperature.max()),
        low_c=float(p.temperature.min()),
        hot_minutes=int((p.temperature >= 40).sum() * d),
        hot_present=int(((p.temperature >= 40) & (p.in_room > 0)).sum() * d),
        hot_out=float(p.outside.max()),
        starts=int((a == 1).sum()),
        others=int((a > 1).sum()),
        asleep_starts=int(((a == 1) & p.sleeping).sum()),
        days_started=int(live.sum()),
        entry_days=int((u["first"] >= 0).sum()),
        scorable=int(u["scorable"].sum()),
        hits=int(u["hit"].sum()),
        zeros=int(zero.sum()),
        zeros_other=int((zero & live).sum()),
        zeros_late=int(u["late"].sum()),
        five_any=int(five(live).any()),
        five_first=int(five(u["hit"]).any()),
        five_mode=int(first),
        follow=int(follow),
        again=int(again),
        full=int(full),
    )


def hourly(p: Panel):
    result = []
    modes = p.mode.reshape(-1, 24, 60 // p.step)
    for value, season, months in [(1, "cool", [7, 8]), (2, "heat", [12, 1])]:
        used = modes[np.isin(p.months, months)] == value
        for h, minutes in enumerate(used.sum(axis=(0, 2)) * p.step):
            result.append(
                dict(
                    season=season,
                    hour=h,
                    minutes=int(minutes),
                    days=len(used),
                    active_days=int(used.any(axis=(1, 2)).sum()),
                )
            )
    return result


def analyse(p: Panel):
    daily = clock(p)
    row = dict(
        home=p.case.key, members=p.members, days=p.case.days, station=station(p.case.seed), step=p.step
    )
    return row | ongoing(p) | cycles(p) | night_stats(p) | ac_stats(p, daily), hourly(p), daily
