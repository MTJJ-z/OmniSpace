"""Pre-enrolled synthetic cohorts for a finite-horizon question timing experiment.

Each pair of members shares household effects, never replies or personal history.
Each possible question has its own outcome. Only a randomly selected one is kept
in the logged training data. The policy sees a prefix of context, never outcomes.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

import numpy as np
from scipy.special import expit

SEEDS = (2039, 3217, 4549, 5711, 6983)
PILOT = (1109, 1259)
SLOTS = (0, 72, 144)  # hours since first scheduled opening
WINDOW = 72
WEEK_END = 168
FOLLOW = 264
NEVER = 1000
REPLIES = ("silent", "off", "keep15", "remind10", "quiet", "exception", "unconfirmed")
# Zero is an opportunity. Any other state closes the gate before timing is scored.
GATES = (
    "open",
    "no_app",
    "unknown",
    "occupied",
    "conflict",
    "paused",
    "exception",
    "no_consent",
    "binding",
    "revoked",
)
CONTEXT = (
    "returns",
    "early",
    "late",
    "reopen",
    "door",
    "full_minutes",
    "dialog",
    "single_task",
    "interrupted",
    "away_soon",
    "noisy",
    "weekend",
    "slot",
)
REVIEW = CONTEXT[:-1]
FOLLOW_GATES = ("open", "unknown", "water", "occupied", "off", "paused", "exception")
SURVEYS = ("goal", "value", "delay10", "omission")
TRAIN = ("fit", "cal", "wait")
GROUPS = ("time", "new", "open", "null", "reversal")
DEV = tuple("dev_" + g for g in GROUPS)
TEST = tuple("test_" + g for g in GROUPS)
# Distinct streams prevent a later revision of one partition changing another.
REGIMES = ("base", "null", "reversal")
DEV_AUDIT = tuple("dev_log_" + g for g in REGIMES)
TEST_AUDIT = tuple("test_log_" + g for g in REGIMES)
AUDIT = DEV_AUDIT + TEST_AUDIT
PARTS = TRAIN + DEV + TEST + AUDIT


@dataclass(frozen=True)
class Design:
    seed: int
    small: bool = False

    def split(self, part):
        if part not in PARTS:
            raise ValueError(part)
        index = PARTS.index(part)
        family = 0 if part == "fit" or part.endswith("_time") else index
        day = (14, 56, 84)[index] if part in TRAIN else 154 if part in DEV else 294
        if part in AUDIT:
            day = 112 if part in DEV_AUDIT else 252
            return Population(part, self.seed, index, family, day, 128 if self.small else 1536)
        n = (256, 128, 128, 96) if self.small else (2560, 1024, 768, 768)
        size = n[0] if family == 0 else n[index] if part in TRAIN else n[-1]
        return Population(part, self.seed, index, family, day, size)


@dataclass(frozen=True)
class Population:
    part: str
    seed: int
    stream: int
    family: int
    day: int
    homes: int

    def rng(self, channel, *, fixed=False):
        # The same household, two independently generated members and stable traits
        # recur only in the later-time arm. Simulated opportunity shocks do not recur.
        scope = self.family if fixed else self.stream
        return np.random.default_rng([self.seed, scope, channel])


class Arrays:
    def arrays(self):
        return {k.name: getattr(self, k.name) for k in fields(self)}


@dataclass(frozen=True)
class Panel(Arrays):
    home: np.ndarray
    member: np.ndarray
    x: np.ndarray
    gate: np.ndarray
    randomized: np.ndarray


@dataclass(frozen=True)
class Answers(Arrays):
    delivery: np.ndarray  # 0 failed, 1 delivered, 2 read, -1 not logged
    lag: np.ndarray  # hours, -1 no answer
    reply: np.ndarray  # REPLIES code or -1 when not logged
    fault: np.ndarray  # 1 wrong member, 2 wrong target
    complaint: np.ndarray  # 1 explicit disruption, 0 explicit acceptable, -1 not rated
    revoke: np.ndarray
    replace: np.ndarray
    follow: np.ndarray
    unsafe: np.ndarray
    ratings: np.ndarray  # independently volunteered judgements at follow-up


@dataclass(frozen=True)
class Hidden:
    fast: np.ndarray
    engaged: np.ndarray
    patience: np.ndarray
    busy: np.ndarray
    door: np.ndarray
    want_off: np.ndarray
    welcome: np.ndarray
    ten: np.ndarray


def hidden(spec):
    rng = spec.rng(51, fixed=True)
    n = 2 * spec.homes
    household = np.repeat(rng.normal(size=spec.homes), 2)

    def personal():
        return rng.normal(size=n)

    fast = 0.24 * household + personal()
    engaged = 0.21 * household + personal()
    patience = personal()
    busy = 0.45 * household + personal()
    door = 0.65 * household + personal()
    want_off = personal() < 0.26 + 0.44 * fast - 0.16 * busy
    welcome = personal() < 0.04 + 0.54 * patience + 0.14 * engaged - 0.24 * busy
    ten = personal() < 0.05 + 0.54 * fast + 0.2 * engaged
    return Hidden(fast, engaged, patience, busy, door, want_off, welcome, ten)


def _history(spec, h):
    # Eligibility was established from two or more earlier, attributed manual
    # returns during the previous seven nights. A return is not a statement of intent.
    rng = spec.rng(110)
    n = 2 * spec.homes
    count = 2 + rng.binomial(5, expit(-0.47 + 0.36 * h.busy))
    early = rng.binomial(count, expit(-0.33 + 0.56 * h.fast + 0.36 * h.want_off))
    late = rng.binomial(count - early, expit(0.13 + 0.28 * h.busy - 0.34 * h.want_off))
    reopen = rng.binomial(count, expit(-1.73 - 0.5 * h.want_off + 0.4 * h.patience))
    assert count.shape == (n,)
    return [count, early, late, reopen]


def _context(spec, h, rng, index):
    n = 2 * spec.homes

    def chance(x):
        return rng.random(n) < expit(x)

    offset = FOLLOW if index == 3 else SLOTS[index]
    weekend = (spec.rng(153).integers(0, 7, n) + offset // 24) % 7 >= 5
    rushed = 0.48 * h.busy + 0.32 * weekend + rng.normal(size=n)
    dialog = chance(-0.34 + 0.54 * h.engaged - 0.43 * rushed)
    solo = chance(0.38 + 0.13 * h.patience - 0.53 * rushed)
    interrupted = chance(-0.77 + 0.72 * rushed)
    leaving = chance(-1.16 + 0.98 * rushed)
    noisy = chance(-0.93 + 0.86 * rushed)
    minutes = np.minimum(
        rng.poisson(np.exp(np.clip(0.95 + 0.24 * h.engaged - 0.36 * rushed, -2, 2.8))), 15
    )
    door = chance(0.43 + 0.62 * h.door - 0.28 * rushed)
    features = [door, minutes, dialog, solo, interrupted, leaving, noisy, weekend]
    seen = [
        np.where(rng.random(n) < p, -1, col)
        for col, p in zip(features, (0.14, 0.09, 0.0, 0.0, 0.07, 0.15, 0.17, 0.0), strict=True)
    ]
    fit = (
        0.77 * dialog
        + 0.46 * solo
        + 0.73 * (minutes >= 3)
        - 0.64 * interrupted
        - 0.74 * leaving
        - 0.58 * noisy
    )
    fit += 0.42 * (dialog & ~interrupted) - 0.65 * (dialog & leaving) - 0.54
    if spec.part.endswith("_null"):
        fit = np.zeros(n)
    if spec.part.endswith("_reversal"):
        fit = -fit
    return seen, fit


def _eligibility(spec):
    n = 2 * spec.homes
    rng = spec.rng(201)
    open_population = spec.part.endswith("_open")
    # Even in the matched arm, revocation or rebinding *after* the last
    # scheduled opening can prevent a delayed answer from being usable.
    minimum = 0 if open_population else SLOTS[-1] + 1

    def cutoff(probability):
        return np.where(rng.random(n) < probability, rng.integers(minimum, FOLLOW + 1, n), NEVER)

    revoke, replace = (
        cutoff(0.13 if open_population else 0.04),
        cutoff(0.11 if open_population else 0.035),
    )
    gate = np.zeros((n, 3), dtype=np.int8)
    if open_population:
        gate = rng.choice(7, size=(n, 3), p=(0.54, 0.21, 0.05, 0.08, 0.04, 0.04, 0.04))
        gate[rng.random(n) < 0.09] = GATES.index("no_consent")
        gate[replace[:, None] <= SLOTS] = GATES.index("binding")
        gate[revoke[:, None] <= SLOTS] = GATES.index("revoked")
    return gate, revoke, replace


def _response(spec, h, index, fit):
    rng = spec.rng(300 + index)
    n = len(fit)

    def chance(x):
        return rng.random(n) < expit(x)

    # Context sensitivity can vanish or reverse under a new response mechanism.
    # No opportunity has access to these variables or the sampled reply.
    if spec.part.endswith("_null"):
        openness = burden = readiness = 0.0
    else:
        openness = 0.56 * h.engaged - 0.24 * h.busy
        burden = 0.4 * h.busy - 0.53 * h.patience
        readiness = 0.14 * index + 0.14 * np.sin(spec.day / 30)
    delivered = chance(3.03 + 0.28 * fit)
    read = delivered & chance(1.91 + 0.49 * fit + 0.53 * openness)
    delivery = delivered.astype(int) + read
    talks = read & chance(0.29 + 0.86 * fit + openness + readiness)
    delay = np.where(
        chance(0.23 - 0.39 * fit),
        rng.choice(
            [8, 24, 53, 72, 96, 154, 290, 340],
            p=[0.18, 0.23, 0.18, 0.08, 0.16, 0.09, 0.05, 0.03],
            size=n,
        ),
        1,
    )
    lag = np.where(talks, delay, -1)
    # A usable goal can exist without reminder consent, and quiet does not name a goal.
    declines = ~h.welcome & chance(-0.05)
    choice = np.select([declines, h.want_off & h.welcome & h.ten, h.want_off], [4, 3, 1], default=2)
    exception = chance(-2.1 + 0.25 * burden)
    explicit = chance(1.46 + 0.34 * fit + 0.42 * openness)
    reply = np.select([~talks, exception, ~explicit], [0, 5, 6], default=choice)
    fault = np.where(talks, rng.choice(3, p=[0.964, 0.024, 0.012], size=n), 0)
    # This is an optional, separate rating of the contact itself. Non-response
    # to the question is not a negative rating.
    disturbed = chance(-1.66 + burden - 0.82 * fit)
    rated = delivered & chance(-0.32 + 0.66 * disturbed + 0.36 * openness + 0.2 * fit)
    complaint = np.where(rated & (fault == 0), disturbed, -1)
    return delivery, lag, reply, fault, complaint


def _follow(spec, h):
    rng = spec.rng(490)
    n = 2 * spec.homes

    def chance(x):
        return rng.random(n) < expit(x)

    x, _ = _context(spec, h, rng, 3)
    door, minutes, dialog, solo, interrupted, leaving, noisy, weekend = x
    # Same independent follow-up occasion and surveys in every policy arm.
    # A persistent preference can disagree with that specific occasion.
    goal = h.want_off ^ chance(-2.27 + 0.56 * weekend + 0.39 * (leaving == 1))
    welcome = h.welcome ^ chance(-2.17 + 0.72 * (noisy == 1) + 0.62 * (interrupted == 1))
    ten = h.ten ^ chance(-1.85 + 0.48 * (leaving == 1))
    omission = goal & chance(-0.04 + 0.24 * h.busy + 0.44 * (interrupted == 1) - 0.54 * (minutes > 4))
    unsafe = rng.choice(7, size=n, p=[0.73, 0.05, 0.05, 0.05, 0.05, 0.04, 0.03])
    volunteered = 0.53 * h.engaged + 0.32 * (dialog == 1)
    labels = np.stack(
        [
            np.where(chance(-0.27 + volunteered), goal, -1),
            np.where(chance(-0.56 + volunteered + 0.4 * (~welcome)), welcome, -1),
            np.where(welcome & chance(-0.33 + volunteered), ten, -1),
            np.where(chance(-0.42 + volunteered + 0.33 * omission), omission, -1),
        ],
        axis=1,
    )
    return x, unsafe, labels


def generate(spec):
    n = 2 * spec.homes
    home = spec.seed * 1_000_000 + spec.family * 10_000 + np.arange(n) // 2
    member = np.arange(n) % 2
    h = hidden(spec)
    history = _history(spec, h)
    gate, revoke, replace = _eligibility(spec)
    if spec.part.endswith("_null"):
        revoke[:] = replace[:] = NEVER
    randomized = spec.rng(512).integers(0, 3, n)
    contexts = []
    outcomes = []
    for j in range(3):
        observed, fit = _context(spec, h, spec.rng(210 + j), j)
        contexts.append(np.stack(history + observed + [np.full(n, j)], axis=1))
        outcomes.append(_response(spec, h, j, fit))
    follow, unsafe, ratings = _follow(spec, h)
    # Later surveys are separately volunteered and verified. Withhold ambiguous identities,
    # withdrawals, unmatched equipment and participants who declined the comparison.
    ratings[
        (unsafe == FOLLOW_GATES.index("unknown"))
        | (revoke <= FOLLOW)
        | (replace <= FOLLOW)
        | (gate == GATES.index("no_consent")).any(axis=1)
    ] = -1
    fields_by_slot = np.stack(outcomes, axis=-1)
    retained = gate == 0
    if spec.part in TRAIN + AUDIT:
        # Policy fitting can use only one randomized, logged response per member.
        retained &= randomized[:, None] == np.arange(3)
    if spec.part in AUDIT:
        # No post-contact behavior is available to the retrospective policy check.
        stop = np.arange(3) > randomized[:, None]
        gate[stop] = GATES.index("no_app")
        for j, current in enumerate(contexts):
            current[stop[:, j]] = -1
    fields_by_slot[:, ~retained] = -1
    panel = Panel(
        home,
        member,
        np.stack(contexts, axis=1).astype(np.int16),
        gate.astype(np.int8),
        randomized.astype(np.int8),
    )
    answers = Answers(
        *(a.astype(np.int16) for a in fields_by_slot),
        revoke.astype(np.int16),
        replace.astype(np.int16),
        np.stack(history + follow, axis=1).astype(np.int16),
        unsafe.astype(np.int8),
        ratings.astype(np.int8),
    )
    return panel, answers
