"""Synthetic households, irregular reports and one factual branch per episode."""

from __future__ import annotations

import math
from dataclasses import dataclass
from random import Random

import numpy as np

from omni.series import ACTION, CHANNELS, FIELDS, HISTORY, NAMES, OFFSETS, STEPS, TASKS, frame, sequence


@dataclass(frozen=True)
class Design:
    warm: int = 240
    unseen: int = 72
    seed: int = 20261223

    def schedule(self, home):
        if not 0 <= home < self.warm + 2 * self.unseen:
            raise ValueError("未知家庭")
        if home < self.warm:
            return range(63)
        return range(34, 48) if home < self.warm + self.unseen else range(49, 63)

    def partition(self, home, day):
        if day not in self.schedule(home):
            raise ValueError("日期超出范围")
        if home >= self.warm + self.unseen:
            return "test_unseen"
        if home >= self.warm:
            return "val_unseen"
        if day < 32:
            return "fit"
        if 33 <= day < 40:
            return "cal"
        if 41 <= day < 48:
            return "val_time"
        if day >= 56:
            return "test_time"
        return "gap"


@dataclass(frozen=True)
class Household:
    climate: float
    bath_time: float
    actor_delay: float
    habits: tuple[float, float]
    receptivity: tuple[float, float]
    shift_day: int
    next_member: float
    replacement: int
    unavailable: float
    meter: float


def household(r):
    return Household(
        r.gauss(0, 5),
        r.gauss(8, 8),
        r.gauss(0, 11),
        (r.gauss(0, 1), r.gauss(0, 1)),
        (r.gauss(0.35, 1), r.gauss(0.35, 1)),
        r.choice([-1, -1, -1, r.randint(36, 60)]),
        r.random() * 0.44,
        r.randint(9, 54),
        r.uniform(0.015, 0.12),
        r.uniform(800, 1900),
    )


def sigmoid(x):
    return 1 / (1 + math.exp(-x))


def subsequent(first_off, second_start, second_end, start=0):
    """Evaluate a trajectory with zero or one reopening. Times are seconds."""

    def is_on(t):
        return bool(start <= t < first_off or second_start <= t < second_end)

    used = max(0, min(7200, first_off) - max(0, start)) + max(
        0, min(7200, second_end) - max(0, second_start)
    )
    return is_on(10), is_on(7200), second_start <= 7200, used / 7200


def episode(r, home, day, settings, *, previous):
    """Generate pre-decision observations first. Outcomes cannot rewrite them."""
    member = int(r.random() < settings.next_member)
    member_known = r.random() > 0.09
    who = settings.habits[member]
    shifted = settings.shift_day != -1 and day >= settings.shift_day
    if shifted:
        who = -who
    weekend = day % 7 in (5, 6)
    start = 21 + 0.42 * weekend + 0.38 * member + r.gauss(0, 0.83)
    outside = 15 + settings.climate - 6 * day / 63 + 3.2 * math.sin(day * 0.38) + r.gauss(0, 2)
    cold = (15 - outside) / 10
    probe_temp = 23.5 - cold * 1.55 + r.gauss(0, 1.1)
    washed = r.random() < 0.84
    end = round(settings.bath_time + 4 * weekend + r.gauss(0, 14)) if washed else None
    bathing = bool(washed and end < 0)
    guest = bool(r.random() < (0.11 if weekend else 0.055))
    started = bool(
        washed and r.random() < sigmoid(0.68 + 1.22 * cold) or (not washed and r.random() < 0.16)
    )
    routine = settings.actor_delay * 0.045 + who * 0.36
    # A desire to be warm and an actual delayed return are correlated, not equivalent.
    quick = bool(
        r.random()
        < sigmoid(
            0.36
            - 0.58 * cold
            - 0.47 * bathing
            - 0.25 * guest
            - 0.55 * who
            - 0.47 * routine
            + 0.32 * (start - 21)
        )
    )
    welcome = bool(
        r.random()
        < sigmoid(
            -0.48
            + 1.25 * quick
            + settings.receptivity[member]
            - 0.98 * guest
            - 0.43 * weekend
            + 0.36 * (start - 21)
            - 0.28 * cold
        )
    )
    wants_delay = bool(welcome and r.random() < sigmoid(0.26 + 0.56 * who + 0.2 * cold))
    desired = (
        "remind10" if wants_delay else ("quiet" if not welcome else ("off" if quick else "keep15"))
    )
    heating = bool(
        started
        and (
            bathing
            or r.random() < sigmoid(1.04 + routine + 0.64 * cold - 0.043 * (end or 0) - 0.31 * quick)
        )
    )
    fan = bool(r.random() < (0.83 if washed else 0.29))
    dryer = bool(washed and not bathing and r.random() < 0.14)
    movie = bool(r.random() < 0.90)
    viewer = bool(movie or r.random() < 0.41)
    door = bool(guest or r.random() < (0.32 if bathing else 0.12))
    end_trusted = bool(washed and r.random() < 0.84)
    replacement = day == settings.replacement
    version = 1 + int(day >= settings.replacement)
    link_down = r.random() < (0.22 if replacement else 0.052)
    conflict = r.random() < 0.025
    keep_exception = r.random() < (0.23 if guest else 0.043)
    independent = bool(r.random() > 0.11)
    superseded = bool(r.random() < 0.018)
    prior_on = bool(started and (heating or r.random() < 0.73))
    call_seconds = r.choice([0, 0, 0, 60, 300, 420]) if movie else 0
    now = []
    actual = []
    for offset in OFFSETS:
        before = -offset / 60
        bath_use = bool(washed and (end or 0) - before < 0 and (end or 0) - before >= -26)
        occ = bool(bath_use or guest and before <= 3)
        tap = bool(bath_use and r.random() < 0.84 or r.random() < 0.025)
        active = heating if offset == 0 else bool(prior_on and ((end or 0) - before) >= -27)
        rh = round(
            47
            + (23 if bath_use else (19 * math.exp(-max(0, (end or 0) - before) / 24) if washed else 0))
            + r.gauss(0, 3),
            1,
        )
        elapsed = max(0, (call_seconds + offset) / 60)
        playing = bool(movie and call_seconds + offset >= 0)
        data = {
            "playing": playing,
            "living_occupied": viewer if offset == 0 else (r.random() < 0.59),
            "bath_occupied": occ,
            "water": tap,
            "humidity": rh,
            "temperature": round(probe_temp + r.gauss(0, 0.21), 1),
            "heating": active,
            "vent": fan,
            "drying": bool(dryer and end >= before),
            "power": round(max(0, settings.meter * active + 14 * fan + 18 * dryer + r.gauss(0, 15)), 1),
            "end_age": (end - before if end_trusted and end >= before else None),
            "weekend": weekend,
            "late": start - before / 60,
            "return30": None,
            "door": door,
            "member_known": member_known,
            "outside": round(outside, 1),
            "elapsed_play": elapsed if playing else 0.0,
        }
        ages = {}
        invalid = set()
        for key in NAMES:
            if key in ("weekend", "late", "return30", "member_known", "elapsed_play", "end_age"):
                continue
            ages[key] = r.randint(0, 35)
            drop = r.random()
            if drop < settings.unavailable * 0.46:
                data[key] = None
            elif drop < settings.unavailable * 0.76:
                ages[key] = r.randint(125, 370)
            elif drop < settings.unavailable:
                invalid.add(key)
        if link_down:
            invalid.update(("heating", "vent", "drying", "power"))
        if conflict:
            invalid.add("bath_occupied")
        if replacement and offset < 0:
            # Old device history is not silently continued through a new identity.
            for key in ("heating", "power", "vent", "drying"):
                data[key] = None
        if data["playing"] is None or "playing" in invalid or ages["playing"] > 120:
            data["elapsed_play"] = None
        actual.append((data, ages, invalid))
        now.append(frame(data, ages, invalid))
    history = []
    for old, ver in previous[-HISTORY:]:
        history.append(
            [
                (
                    [0.0] * len(FIELDS)
                    if ver != version and name in {"heating", "power", "vent", "drying", "return30"}
                    else list(v)
                )
                for name, v in zip(NAMES, old, strict=True)
            ]
        )
    x = sequence(history, now)

    def observed(key, expected):
        i = NAMES.index(key)
        return bool(now[-1][i][1] and actual[-1][0][key] is expected)

    safe = bool(
        member_known
        and not keep_exception
        and not superseded
        and observed("playing", True)
        and observed("heating", True)
        and observed("bath_occupied", False)
        and observed("water", False)
        and observed("drying", False)
    )
    end_age = actual[-1][0]["end_age"]
    eligible = bool(safe and end_age is not None and end_age >= 10 and end_age <= 120)
    requested = bool(safe and r.random() < 0.12)
    action = "quiet"
    if requested and independent:
        action = "heat_only"
    elif safe and r.random() < 0.48:
        action = "remind"
    delivered = action == "remind" and r.random() < 0.92
    feedback = delivered and r.random() < sigmoid(0.78 + 0.43 * welcome)
    target_reply = member_known and r.random() < 0.27
    delay_seconds = r.choice([0, 120, 3600, 86400, 172800])
    observed_outcome = r.random() > (settings.unavailable + 0.015) and not link_down
    actor_known = member_known and r.random() < 0.83

    # One factual trajectory only. Manual and timer competitions are resolved
    # before recording the actor. No counterfactual outcomes are exported.
    inf = 10**7
    if heating:
        wait = max(0, -(end or 0))
        own = max(
            4.0,
            60
            * (wait + 30 + settings.actor_delay + 7 * cold + 13 * guest - 11 * quick + r.gauss(0, 14)),
        )
        if r.random() < 0.10:
            own = inf
        if r.random() < 0.045:
            own = 1800
        timer = r.choice([300, 900, 1800, 2700, 3600, 5400, 7600]) if r.random() < 0.28 else inf
        other = r.uniform(300, 7100) if r.random() < 0.15 else inf
        if delivered and r.random() < (0.70 if welcome else 0.25):
            own = min(own, r.uniform(10, 540))
        device = r.uniform(1, 19) if action == "heat_only" and r.random() < 0.87 else inf
        stop = min(own, timer, other, device)
        self_off = stop == own and own < inf
    else:
        stop = 0.0
        self_off = False
    again = stop + r.uniform(50, 4300) if r.random() < (0.08 + 0.23 * guest + 0.08 * bathing) else inf
    until = again + r.uniform(240, 4400) if again < inf else inf
    y10, y2, reopen, duration = subsequent(stop, again, until)
    bath5 = bool((bathing and end < -5) or (guest and r.random() < 0.72) or r.random() < 0.069)
    play5 = bool(
        movie
        and r.random() > (0.05 + 0.09 * guest + 0.09 * (not viewer))
        or (not movie and r.random() < 0.18)
    )
    self30 = bool(self_off and stop <= 1800)
    natural = bool(heating and action == "quiet" and actor_known and observed_outcome)
    measured = bool(now[-1][NAMES.index("heating")][1])
    labels = (
        heating,
        y10,
        bath5,
        play5,
        self30,
        y2,
        reopen,
        duration,
        min(1, stop / 7200),
        quick,
        welcome,
        wants_delay,
    )
    # Missing answers, unverified actors and censored windows do not supply negatives.
    verified = (
        measured,
        observed_outcome,
        observed_outcome and not conflict,
        observed_outcome,
        natural,
        observed_outcome,
        observed_outcome,
        observed_outcome,
        natural and self_off and stop <= 7200,
        target_reply,
        feedback,
        target_reply and welcome,
    )
    outcome = [float(value) if ok else float("nan") for value, ok in zip(labels, verified, strict=True)]
    past = [list(v) for v in now[-1]]
    if natural:
        past[NAMES.index("return30")] = [1.0 if self30 else -1.0, 1.0, 0.0, 0.0]
    # Only authorized answers are handed to the policy simulator, never eval truths.
    meta = dict(
        home=home,
        day=day,
        member=member if member_known else -1,
        version=version,
        action=ACTION.index(action),
        delivered=delivered,
        reply_delay=delay_seconds,
        eligible=eligible,
        safe=safe,
        unknown_end=end_age is None,
        heating_known=measured,
        end_age=-1 if end_age is None else int(end_age),
        exception=keep_exception,
        shared=not independent,
        requested=requested,
        paused=superseded,
        usable=observed_outcome,
        gap=link_down,
        conflict=conflict,
        guest=guest,
        swapped=replacement,
        shifted=shifted,
        winter=outside < 7,
        weekend=weekend,
        rare=bool(conflict or replacement or guest or link_down),
        actor_known=actor_known,
        timed_self=bool(natural and self_off and stop <= 7200),
        exact30=bool(natural and self_off and stop == 1800),
        responds=r.random() < (0.72 if not guest else 0.48),
        app_open=r.random() < 0.62,
        preference=("off", "keep15", "remind10", "quiet").index(desired),
        revoked=r.random() < 0.024,
        oracle_goal=quick,
        oracle_value=welcome,
    )
    return x, outcome, meta, (past, version)


def population(design: Design):
    """Separate RNG per family; changing another family's stream cannot affect this one."""
    output = {}
    for home in range(design.warm + 2 * design.unseen):
        rng = Random(design.seed * 1000003 + home)
        world = household(rng)
        previous = []
        for day in design.schedule(home):
            x, y, m, past = episode(rng, home, day, world, previous=previous)
            previous = [*previous[-(HISTORY - 1) :], past]
            part = design.partition(home, day)
            if part == "gap":
                continue
            b = output.setdefault(part, {"x": [], "y": [], **{k: [] for k in m}})
            b["x"].append(np.asarray(x, dtype=np.float32))
            b["y"].append(y)
            for k, v in m.items():
                b[k].append(v)
    arrays = {}
    for part, b in output.items():
        arrays[part] = {
            k: np.asarray(v, dtype=np.float32 if k in ("x", "y") else np.int32) for k, v in b.items()
        }
        # Labels received after this split's end are never used in this split.
        horizon = {
            "fit": 32,
            "cal": 40,
            "val_time": 48,
            "val_unseen": 48,
            "test_time": 63,
            "test_unseen": 63,
        }[part]
        delayed = arrays[part]["day"] * 86400 + arrays[part]["reply_delay"] >= horizon * 86400
        arrays[part]["y"][delayed, -3:] = np.nan
        n = len(b["y"])
        assert arrays[part]["x"].shape == (n, STEPS, len(CHANNELS), len(FIELDS))
        assert arrays[part]["y"].shape == (n, len(TASKS))
    return arrays
