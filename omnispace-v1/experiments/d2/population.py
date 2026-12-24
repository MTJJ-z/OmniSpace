"""Fixed D1 wait, one D2 per episode. Separate views, historical logs and oracle.

The four opportunities are independent simulations given the pre-existing
participant profile. No choice, response or outcome feeds into a later copy.
Only the policy's remaining single-opportunity budget persists.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

import numpy as np
from scipy.special import expit

from omni.d2 import DELIVERY, FEATURES, FOLLOW, RATING_HOURS, REASONS, SLOTS

PILOT = (8117, 9539)
SEEDS = (12539, 14323, 15359, 17837, 19429)
TRAIN = ("train", "cal")
DEV = ("dev_time", "dev_new")
TEST = ("test_time", "test_new", "test_shift", "test_null", "test_open")
PARTS = TRAIN + DEV + TEST
SHUT, RESTART, END = range(3)


@dataclass(frozen=True)
class Design:
    seed: int
    small: bool = False

    def __post_init__(self):
        if self.seed not in (PILOT if self.small else SEEDS):
            raise ValueError("试跑与正式种子须分开")

    def cohort(self, part):
        # Home indexes 0..4095 supply stable profiles for later-time cohorts.
        # New families are disjoint, including between stress conditions.
        if part not in PARTS:
            raise ValueError("未知数据分区")
        train, cal, dev, test = (256, 96, 80, 112) if self.small else (4096, 896, 960, 1280)
        if part == "train":
            return 0, train, 0
        if part == "cal":
            return 5000, cal, 200
        if part == "dev_time":
            return 0, dev, 400
        if part == "test_time":
            return train - test, test, 600
        return 10000 * PARTS.index(part), dev if part in DEV else test, 400 if part in DEV else 600


class Arrays:
    def export(self):
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass(frozen=True)
class Panel(Arrays):
    """The predictor may see only the current 16 channels and feasibility."""

    home: np.ndarray
    person: np.ndarray
    day: np.ndarray
    x: np.ndarray
    gate: np.ndarray
    uniform: np.ndarray  # independent baseline schedule, never the logged choice


@dataclass(frozen=True)
class Observed(Arrays):
    """Evidence from the one randomized branch. Missing appraisals are NaN."""

    assigned: np.ndarray
    propensity: np.ndarray  # P(remind | pre-decision context), zero when blocked
    route: np.ndarray
    timing: np.ndarray
    rating: np.ndarray
    hours: np.ndarray
    survey: np.ndarray
    gap: np.ndarray  # censoring for an additional missing-telemetry sensitivity study


@dataclass(frozen=True)
class Oracle(Arrays):
    """Sealed simulation diagnostics. Neither selectors nor estimators receive this object."""

    quiet: np.ndarray
    remind: np.ndarray
    route: np.ndarray
    welcome: np.ndarray
    survey_quiet: np.ndarray
    survey_remind: np.ndarray
    unmet: np.ndarray


def minutes(timing, window=FOLLOW):
    if type(window) is not int or not 0 <= window <= FOLLOW:
        raise ValueError("超出复查后的观察窗口")
    stop, restart, end = np.moveaxis(timing.astype(int), -1, 0)
    return np.minimum(window, stop) + np.minimum(window, end) - np.minimum(window, restart)


def validate_timing(timing):
    if (
        timing.shape[-1] != 3
        or timing.dtype.kind not in "iu"
        or np.any(timing < 1)
        or np.any(timing > FOLLOW)
        or np.any(
            (timing[..., RESTART] < FOLLOW)
            & ((timing[..., SHUT] >= timing[..., RESTART]) | (timing[..., RESTART] >= timing[..., END]))
        )
        or np.any((timing[..., RESTART] == FOLLOW) & (timing[..., END] != FOLLOW))
    ):
        raise ValueError("关停、重开与结束时刻不一致")


def _timing(stop, again, delay, dwell):
    stop = np.minimum(stop, FOLLOW)
    restart = np.where(again, np.minimum(stop + delay, FOLLOW), FOLLOW)
    end = np.minimum(restart + dwell, FOLLOW)
    return np.stack((stop, restart, end), axis=-1).astype(np.int16)


def _profile(design, first, homes):
    # Draw by stable household index to reproduce the same profiles later.
    rng = np.random.default_rng([design.seed, 0])
    n = first + homes
    shared = rng.standard_normal((n, 1, 3))[first:]
    personal = np.random.default_rng([design.seed, 1]).standard_normal((n, 2, 3))[first:]
    return (0.6 * shared + 0.8 * personal).reshape(2 * homes, 1, 3)


def _contexts(design, part, rng):
    first, homes, day = design.cohort(part)
    home = np.repeat(design.seed * 100_000 + np.arange(first, first + homes, dtype=np.int64), 2)
    person = np.tile(np.arange(2), homes)
    habit, affinity, warmth = np.moveaxis(_profile(design, first, homes), -1, 0)
    shape = (len(home), SLOTS)
    shift = part == "test_shift"
    # All summary channels below come from synthetic, pre-period histories,
    # not answers or actions from any of the four current trials.
    late = rng.binomial(7, expit(-0.6 + 1.1 * habit + 0.35 * warmth), size=shape)
    reopened = rng.binomial(7, expit(-2.2 + warmth), size=shape)
    missed = rng.binomial(3, expit(-1.8 + 0.75 * habit + 0.4 * affinity), size=shape)
    preference = rng.binomial(1, expit(-0.5 + 0.85 * affinity - 0.5 * warmth), size=shape)
    rated = rng.binomial(3, expit(0.2 + 0.4 * affinity), size=shape)
    quiet, returned, long, interrupted, together, cool, weak, guest, falling, manual = (
        rng.random((10, *shape))
        < np.array(
            [
                0.67,
                0.28,
                0.56,
                0.25,
                0.32,
                0.54 if shift else 0.22,
                0.20,
                0.17 if shift else 0.045,
                0.72,
                0.35,
            ]
        )[:, None, None]
    ).astype(np.int8)
    days = day + 42 * np.arange(SLOTS) + person[:, None] * 9 + rng.integers(0, 7, size=shape)
    weekend = (days % 7 >= 5).astype(np.int8)
    x = np.stack(
        (
            late,
            reopened,
            missed,
            preference,
            rated,
            quiet,
            returned,
            long,
            weekend,
            interrupted,
            together,
            cool,
            weak,
            guest,
            falling,
            manual,
        ),
        axis=-1,
    ).astype(np.int8)
    assert x.shape[-1] == len(FEATURES)
    gate = np.zeros(shape, dtype=np.int8)
    if part == "test_open":
        gate = np.where(rng.random(shape) < 0.33, rng.integers(1, len(REASONS), size=shape), 0).astype(
            np.int8
        )
    uniform = rng.integers(SLOTS, size=len(home))
    return Panel(home, person, days, x, gate, uniform), (habit, affinity, warmth)


def propensity(panel):
    """Pre-assignment randomization; scores are not choice probabilities."""
    x = np.moveaxis(panel.x.astype(float), -1, 0)
    late, _, _, off, _, quiet, _, long, _, busy, _, cool, weak, _, falling, _ = x
    logit = (
        -1.8
        + 0.50 * late
        + 1.1 * long
        + 0.60 * off
        + 0.5 * quiet
        - 0.75 * busy
        + 0.6 * cool
        - 0.7 * weak
        - 0.65 * falling
    )
    return np.where(panel.gate == 0, 0.12 + 0.76 * expit(logit), 0.0)


def _branches(panel, latent, part, rng):
    habit, affinity, warmth = latent
    shape = panel.gate.shape

    def chance(z):
        return rng.random(shape) < expit(z)

    (
        late,
        reopened,
        missed,
        preference,
        rated,
        quiet,
        returned,
        long,
        weekend,
        interrupted,
        together,
        cool,
        weak,
        guest,
        falling,
        manual,
    ) = np.moveaxis(panel.x.astype(float), -1, 0)
    # A wish to stop and an observed shutdown time are distinct random quantities.
    unmet = chance(
        -0.7
        + 0.6 * affinity
        + 0.35 * habit
        + 0.5 * preference
        + 0.18 * missed
        + 0.9 * falling
        - 0.72 * cool
        - 0.5 * guest
        - 0.8 * warmth
        - 0.65 * returned
    )
    delayed = chance(
        -1.35
        + 0.78 * habit
        + 0.30 * late
        + 1.05 * long
        + 0.42 * weekend
        + 0.40 * cool
        - 0.97 * manual
        - 0.6 * returned
        + 0.38 * together
        + 0.22 * interrupted
    )
    stop = np.where(delayed, rng.integers(26, 97, shape), rng.integers(2, 24, shape))
    reopen = chance(
        -3.5 + 0.35 * reopened + 0.92 * warmth + 0.68 * cool + 1.7 * guest + 0.47 * returned
    )
    delay = rng.integers(3, 22, shape)
    dwell = rng.integers(10, 45, shape)
    quiet_path = _timing(stop, reopen, delay, dwell)
    # Revocation after assignment or a network failure stays in the assigned arm.
    blocked = chance(-3.7 + 1.1 * interrupted + 1.3 * guest)
    failed = chance(-3.15 + 1.8 * weak)
    read = chance(0.60 + 0.50 * quiet - 0.95 * interrupted - 0.70 * together + 0.30 * rated)
    route = np.select([blocked, failed, read], [1, 2, 4], default=3).astype(np.int8)
    delivered = route >= DELIVERY.index("delivered")
    shift = part == "test_shift"
    positive = chance(
        -0.5
        + 1.35 * unmet
        + 0.50 * affinity
        + 0.55 * quiet
        - 0.87 * interrupted
        - 0.76 * together
        - 0.64 * guest
        - 0.75 * cool
        + 0.39 * preference
        - 0.5 * manual
        + shift * (1.1 * together - 1.2 * quiet)
    )
    # Some people act despite disliking the intervention. Others like it and
    # never act. The experiment never uses a shutdown as an appraisal.
    reacts = delivered & chance(
        -1.8
        + 0.9 * unmet
        + 0.56 * positive
        + 0.82 * read
        + 0.40 * quiet
        - 0.6 * interrupted
        - 0.53 * together
        - 0.80 * guest
        - 0.35 * cool
        + shift * (1.3 * together - 1.2 * quiet)
    )
    soon = np.minimum(stop, rng.integers(1, 14, shape))
    switched = np.where(reacts, soon, stop)
    bounce = reacts & chance(
        -1.5 - 1.35 * unmet + 0.98 * cool + 0.86 * guest - 0.57 * positive + 0.5 * warmth
    )
    after = _timing(switched, reopen | bounce, delay, dwell + np.where(bounce, 18, 0))
    if part == "test_null":
        after = quiet_path.copy()
    # Agreed post-event survey in BOTH arms about fit with that night's
    # goal. A missing response is never filled from the heating endpoint.
    draw = rng.random(shape)

    def unsuitable(path):
        on = minutes(path, 30)
        return draw < expit(-2.0 + np.where(unmet, 0.11 * on, 0.11 * (20 - on)) + 0.30 * guest)

    return Oracle(quiet_path, after, route, positive, unsuitable(quiet_path), unsuitable(after), unmet)


def _log(panel, truth, rng):
    """Keep observed outcomes for the realized assignment only."""
    prob = propensity(panel)
    shape = prob.shape
    action = rng.random(shape) < prob
    route = np.where(action, truth.route, 0).astype(np.int8)
    delivered = route >= DELIVERY.index("delivered")
    timing = np.where(action[..., None], truth.remind, truth.quiet)
    _, _, _, _, rated, _, _, _, _, busy, _, _, weak, guest, _, _ = np.moveaxis(
        panel.x.astype(float), -1, 0
    )
    # Both appraisals and the common survey are selectively missing.
    delay = rng.choice([0, 6, 12, 36, 72, 96], size=shape, p=[0.18, 0.16, 0.32, 0.14, 0.10, 0.10])
    reply = delivered & (
        rng.random(shape)
        < expit(
            -0.4
            + 1.3 * truth.welcome
            + 0.2 * (route == 4)
            + 0.19 * (rated - 1)
            - 0.65 * busy
            - 0.3 * weak
        )
    )
    known = reply & (delay <= RATING_HOURS)
    hours = np.where(known, delay, -1).astype(np.int16)
    rating = np.where(known, np.where(truth.welcome, 1.0, -1.0), np.nan)
    fit = np.where(action, truth.survey_remind, truth.survey_quiet)
    responded = rng.random(shape) < expit(
        0.65 - 1.55 * fit + 0.45 * delivered - 0.8 * weak - 0.55 * busy
    )
    survey = np.where(responded, fit.astype(float), np.nan)
    # Keep the complete endpoint as the main trial and erase it in the
    # separate sensitivity analysis. Dependence on the outcome is deliberate.
    gap = rng.random(shape) < expit(
        -4.4 + 0.036 * minutes(timing) + 0.95 * weak + 0.65 * guest + 0.48 * action
    )
    return Observed(action, prob, route, timing, rating, hours, survey, gap)


def generate(design, part):
    streams = np.random.SeedSequence([design.seed, 10 + PARTS.index(part)]).spawn(3)
    context, paths, assignment = map(np.random.default_rng, streams)
    panel, latent = _contexts(design, part, context)
    truth = _branches(panel, latent, part, paths)
    return panel, _log(panel, truth, assignment), truth


def check_panel(panel, design, part):
    first, n, start = design.cohort(part)
    people = 2 * n
    shape = (people, SLOTS)
    for key, v in panel.export().items():
        expected = (
            (people,)
            if key in ("home", "person", "uniform")
            else (*shape, len(FEATURES))
            if key == "x"
            else shape
        )
        if v.shape != expected or v.dtype.kind not in "ui":
            raise ValueError("上下文结构改变")
    members = np.tile((0, 1), n)
    expected = np.repeat(design.seed * 100_000 + np.arange(first, first + n), 2)
    if not (np.array_equal(panel.home, expected) and np.array_equal(panel.person, members)):
        raise ValueError("家庭与成员不属于本分区")
    start_day = start + 42 * np.arange(SLOTS) + members[:, None] * 9
    if np.any((panel.day < start_day) | (panel.day > start_day + 6)):
        raise ValueError("活动时间越界")
    if not np.array_equal(panel.x[..., FEATURES.index("weekend")], panel.day % 7 >= 5):
        raise ValueError("日历证据冲突")
    if (
        np.any((panel.gate < 0) | (panel.gate >= len(REASONS)))
        or (part != "test_open" and panel.gate.any())
        or np.any((panel.uniform < 0) | (panel.uniform >= SLOTS))
        or np.any(panel.x < 0)
        or np.any(panel.x > np.array([7, 7, 3, 1, 3] + [1] * (len(FEATURES) - 5)))
    ):
        raise ValueError("非法状态或预算")


def check_log(panel, row):
    for key, v in row.export().items():
        expected = (*panel.gate.shape, 3) if key == "timing" else panel.gate.shape
        if v.shape != expected:
            raise ValueError("分支长度不一致")
    validate_timing(row.timing)
    if not np.allclose(row.propensity, propensity(panel), rtol=0, atol=1e-14):
        raise ValueError("选择概率与既定策略不匹配")
    if (
        row.assigned.dtype.kind != "b"
        or row.gap.dtype.kind != "b"
        or row.route.dtype.kind not in "iu"
        or np.any((row.route < 0) | (row.route >= len(DELIVERY)))
        or not np.array_equal(row.assigned, row.route != 0)
        or np.any(row.assigned & (panel.gate != 0))
    ):
        raise ValueError("候选、选择与送达状态不一致")
    known = ~np.isnan(row.rating)
    if (
        row.hours.dtype.kind != "i"
        or np.any(row.hours[~known] != -1)
        or np.any(known & ((row.hours < 0) | (row.hours > RATING_HOURS) | (row.route < 3)))
        or not np.isin(row.rating[known], [-1.0, 1.0]).all()
        or not np.isin(row.survey[~np.isnan(row.survey)], [0.0, 1.0]).all()
    ):
        raise ValueError("不能使用未送达、过期或无效评价")


def check_oracle(row, truth):
    for key, value in truth.export().items():
        timeline = key in ("quiet", "remind")
        expected = row.timing.shape if timeline else row.route.shape
        if value.shape != expected:
            raise ValueError("模拟副本不匹配")
        if timeline:
            validate_timing(value)
        elif key == "route":
            if value.dtype.kind not in "iu" or np.any((value < 1) | (value >= len(DELIVERY))):
                raise ValueError("非法模拟送达")
        elif value.dtype.kind != "b":
            raise ValueError("模拟核对标签不完整")
    unreached = truth.route < 3
    actual = np.where(row.assigned[..., None], truth.remind, truth.quiet)
    survey = np.where(row.assigned, truth.survey_remind, truth.survey_quiet)
    if (
        np.shares_memory(truth.quiet, truth.remind)
        or not np.array_equal(truth.quiet[unreached], truth.remind[unreached])
        or not np.array_equal(row.timing, actual)
        or not np.array_equal(row.route, np.where(row.assigned, truth.route, 0))
        or np.any(np.isfinite(row.rating) & ((row.rating == 1) != truth.welcome))
        or np.any(np.isfinite(row.survey) & (row.survey != survey))
    ):
        raise ValueError("已记录分支与模拟留底不一致")
