"""Record a member's first four passing reviews on one shared event stream.

Only the simulator inspects unobserved causes of a failed review. The policy
never receives response labels, counterfactual trajectories or a future gate.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from scipy.special import expit

from omni.d2 import FEATURES, REASONS, SLOTS
from omni.d2_policy import CAPS

from ..d2 import population as prior

PILOT = (6173, 7297)
FORMAL = (43313, 44701, 46817, 48341, 49919)
GROUPS = ("new", "later", "busy", "shift", "null")
DAY_ZERO = 1040
GAP = 42
CLOSED = -1  # after stopping, not an observed veto


@dataclass(frozen=True)
class Cohort:
    noise: int
    group: str

    def __post_init__(self):
        if self.noise not in PILOT + FORMAL or self.group not in GROUPS:
            raise ValueError("未知批次或场景")

    @property
    def pilot(self):
        return self.noise in PILOT

    @property
    def model(self):
        return prior.SEEDS[(PILOT if self.pilot else FORMAL).index(self.noise)]

    @property
    def wave(self):
        if self.group == "later":
            return Wave(self.model, 960 if self.pilot else 1200, self.homes)
        return Wave(self.noise, GROUPS.index(self.group) * 10_000, self.homes)

    @property
    def homes(self):
        return 160 if self.pilot else 1280

    @property
    def pattern(self):
        return {"shift": "test_shift", "null": "test_null"}.get(self.group, "test_new")


@dataclass(frozen=True)
class Wave:
    seed: int
    first: int
    homes: int
    start: int = DAY_ZERO

    def cohort(self, part):
        return self.first, self.homes, self.start


@dataclass(frozen=True)
class Stream(prior.Arrays):
    home: np.ndarray
    person: np.ndarray
    day: np.ndarray  # day of each passing opportunity only
    x: np.ndarray  # [people, passes, features], no inputs on vetoed nights
    uniform: np.ndarray  # independent random schedule shared by the two clocks
    reason: np.ndarray  # chronological, -1 from the end of this person's follow-up

    def positions(self):
        return np.nonzero(self.reason == 0)[1].reshape(len(self.home), SLOTS)

    def passed(self):
        return prior.Panel(
            self.home, self.person, self.day, self.x, np.zeros_like(self.day), self.uniform
        )

    def calendar(self):
        # The j-th calendar review, including vetoes, on exactly the same stream.
        gate = self.reason[:, :SLOTS]
        rank = np.maximum(np.cumsum(gate == 0, axis=1) - 1, 0)
        i = np.arange(len(self.home))[:, None]
        day = np.where(gate == 0, self.day[i, rank], 0)
        x = np.where((gate == 0)[..., None], self.x[i, rank], 0)
        return prior.Panel(self.home, self.person, day, x, gate, self.uniform)


def check(stream, cohort):
    n = 2 * cohort.homes
    wave = cohort.wave
    shape = (n, SLOTS)
    if any(a.dtype.kind not in "iu" for a in stream.export().values()):
        raise ValueError("机会编码必须是整数")
    r = stream.reason
    if (
        r.ndim != 2
        or r.shape[0] != n
        or r.shape[1] < SLOTS
        or np.any(r < CLOSED)
        or np.any(r >= len(REASONS))
        or np.any(r == REASONS.index("trial_consent"))
        or np.any((r == 0).sum(axis=1) != SLOTS)
    ):
        raise ValueError("缺少合格机会或存在非法拦截码")
    pos = stream.positions()
    ended = np.arange(r.shape[1])[None, :] > pos[:, -1:]
    if not np.array_equal(r == CLOSED, ended) or ended[:, -1].all():
        raise ValueError("停止后仍有记录或多余填充")
    home = wave.seed * 100_000 + wave.first + np.arange(n) // 2
    if (
        not np.array_equal(home, stream.home)
        or not np.array_equal(np.arange(n) % 2, stream.person)
        or stream.uniform.shape != (n,)
        or np.any((stream.uniform < 0) | (stream.uniform >= SLOTS))
    ):
        raise ValueError("家庭、成员或抽签错误")
    starts = DAY_ZERO + GAP * pos + 9 * stream.person[:, None]
    if (
        stream.x.shape != (*shape, len(FEATURES))
        or np.any(stream.x < 0)
        or np.any(stream.x > np.asarray(CAPS))
        or stream.day.shape != shape
        or np.any(stream.day < starts)
        or np.any(stream.day > starts + 6)
        or not np.array_equal(stream.x[..., FEATURES.index("weekend")], stream.day % 7 >= 5)
    ):
        raise ValueError("预决策数据或时间错误")


def vetoes(panel, group, rng):
    # Data-generating process, NOT a gate inferred by the decision maker.
    # Consent for simulation is fixed. Vetoes concern a single opportunity.
    p = 0.33
    if group in ("busy", "shift", "null"):
        x = dict(zip(FEATURES, np.moveaxis(panel.x.astype(float), -1, 0), strict=True))
        p = expit(
            -1.52
            + 1.10 * x["interrupted"]
            + 1.25 * x["extra_guest"]
            + 1.20 * x["weak_link"]
            + 0.65 * x["watching_together"]
            + 0.34 * x["cool"]
            + 0.10 * x["prior_late"]
        )
    stop = rng.random(panel.gate.shape) < p
    code = rng.integers(2, len(REASONS), size=stop.shape, dtype=np.int8)
    return np.where(stop, code, 0).astype(np.int8)


def generate(cohort):
    seeds = np.random.SeedSequence([cohort.noise, 60731, GROUPS.index(cohort.group)]).spawn(4)
    context, checks, paths, draw = map(np.random.default_rng, seeds)
    n = cohort.homes * 2
    codes = []
    accepted = np.zeros(n, dtype=np.int32)
    days = np.zeros((n, SLOTS), dtype=np.int64)
    rows = np.zeros((n, SLOTS, len(FEATURES)), dtype=np.int8)
    # No deadline-based dropping, backfilling, or rewinding to an earlier opportunity.
    while np.any(accepted < SLOTS):
        if len(codes) >= 1024:
            raise RuntimeError("未取得四次合格机会，停止整项试验")
        chunk = replace(cohort.wave, start=DAY_ZERO + GAP * len(codes))
        panel, latent = prior._contexts(chunk, cohort.pattern, context)
        if not codes:
            uniform = panel.uniform.copy()
        reasons = vetoes(panel, cohort.group, checks)
        for j, reason in enumerate(reasons.T):
            recorded = np.where(accepted < SLOTS, reason, CLOSED)
            codes.append(recorded)
            i = np.flatnonzero(recorded == 0)
            rows[i, accepted[i]] = panel.x[i, j]
            days[i, accepted[i]] = panel.day[i, j]
            accepted[i] += 1
            if np.all(accepted == SLOTS):
                break
    stream = Stream(panel.home, panel.person, days, rows, uniform, np.column_stack(codes))
    check(stream, cohort)
    eligible = stream.passed()
    # Household traits are time-invariant. Only the four allowed rows have outcomes.
    hidden = prior._branches(eligible, latent, cohort.pattern, paths)
    logged = prior._log(eligible, hidden, draw)
    prior.check_log(eligible, logged)
    prior.check_oracle(logged, hidden)
    if cohort.group == "null" and not np.array_equal(hidden.quiet, hidden.remind):
        raise ValueError("零效应对照出现路径差异")
    return stream, logged, hidden
