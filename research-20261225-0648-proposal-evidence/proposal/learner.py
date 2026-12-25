"""One immutable trial at a time. No data access, review choices or simulation internals."""

from dataclasses import dataclass, field
from math import floor, isfinite, log, log1p
from statistics import median
from typing import Protocol

from homelearn.contracts import OFF, Mode
from homelearn.service.types import Cue, Fact, Observation, Rule

# Candidate cut points are fixed before looking at the individual household.
CUTS = {
    "guests": 0,
    "exercise": 0,
    "workday": 0,
    "showering": 0,
    "tv": 0,
    "window": 0,
    "people": 1,
    "living": 24,
    "humidity": 60,
    "price": 0.7,
    "outdoor": 22,
}


@dataclass(frozen=True, slots=True)
class Context:
    name: str = ""
    above: bool = False

    def applies(self, cue):
        if not self.name:
            return True
        x = cue.fields.get(self.name)
        return x is not None and isfinite(x) and (x > CUTS[self.name]) == self.above

    def __str__(self):
        return f"{self.name}{'>' if self.above else '<='}{CUTS[self.name]}" if self.name else ""


@dataclass(frozen=True, slots=True)
class Plan:
    rule: Rule
    condition: Context = Context()

    def fires(self, cue: Cue | None):
        return bool(
            cue
            and (cue.indoor - self.rule.trigger) * self.rule.direction >= 0
            and self.condition.applies(cue)
        )

    def action(self, cue):
        return self.rule.action(cue) if self.fires(cue) else OFF

    def hit(self, observation):
        if not observation.natural:
            raise ValueError("masked or incomplete evidence")
        chosen = observation.chosen
        return chosen.mode == self.rule.mode and abs(self.rule.target - chosen.target) <= 1


class Generator(Protocol):
    def propose(self, recent: list[Fact]) -> Plan | None: ...


@dataclass(frozen=True)
class ShortRule:
    contextual: bool = False

    def propose(self, recent):
        if not recent or not recent[-1].evidence.chosen.on:
            return None
        mode = recent[-1].evidence.chosen.mode
        sign = 1 if mode == Mode.COOL else -1
        same = [f for f in recent if f.evidence.chosen.mode == mode][-9:]
        target = floor(median(f.evidence.chosen.target for f in same) + 0.5)
        possible = [floor(f.cue.indoor * sign) for f in same if (f.cue.indoor - target) * sign >= 1]
        if not possible:
            return None
        # Never extrapolate the trigger more than 2 degrees past observed settings.
        low = max(sign * target + 1, min(possible) - 2)
        high = min(42 if sign == 1 else -8, max(possible))
        best = None
        best_score = -float("inf")
        for edge in range(low, high + 1):
            trial = Plan(Rule(mode, sign * edge, target))
            events = [(f.cue, 1 if trial.hit(f.evidence) else -2) for f in recent if trial.fires(f.cue)]
            score = sum(gain for _, gain in events)
            if score > best_score:
                best, best_score = trial, score
            if not self.contextual or len(events) < 4 or score == len(events):
                continue
            for name in CUTS:
                for above in (False, True):
                    cond = Context(name, above)
                    subset = [gain for cue, gain in events if cond.applies(cue)]
                    if subset.count(1) >= 3 and sum(subset) - 1.5 > best_score:
                        best = Plan(trial.rule, cond)
                        best_score = sum(subset) - 1.5
        return best


def near(cue, last):
    if last is None or cue.day != last.day + 1 or abs(cue.indoor - last.indoor) > 2:
        return False
    a, b = cue.fields.get("outdoor"), last.fields.get("outdoor")
    # When outside readings are unavailable use the conservative indoor-only discount.
    return not (a is not None and b is not None and isfinite(a) and isfinite(b)) or abs(a - b) <= 3


@dataclass(frozen=True, slots=True)
class Point:
    day: int
    plan: Plan
    born: int
    trial: int
    n: int
    wins: int
    exact: int
    last_hit: bool
    mass: float
    good: float
    recent_rate: float
    separation: float
    mean_margin: float
    train_n: int
    train_rate: float
    counter: int
    starts: int
    streak: int

    @property
    def beta(self):
        return (1 + self.wins) / (2 + self.n)

    @property
    def discounted(self):
        return (1 + self.good) / (2 + self.mass)

    @property
    def log_e(self):
        # Conditional H0: each *scorable* future match probability <= .60.
        # Against .90, allocate alpha_j=.10/(j*(j+1)) BEFORE trial j starts.
        return self.wins * log(0.9 / 0.6) + (self.n - self.wins) * log(0.1 / 0.4)

    @property
    def crosses(self):
        return self.log_e >= log(10 * self.trial * (self.trial + 1))

    def features(self):
        return dict(
            log_n=log1p(self.n),
            beta=self.beta,
            blocked=self.discounted,
            exact_rate=self.exact / self.n,
            recent=self.recent_rate,
            log_mass=log1p(self.mass),
            separated=self.separation,
            margin=self.mean_margin,
            heat=int(self.plan.rule.mode == Mode.HEAT),
            conditioned=int(bool(self.plan.condition.name)),
            train_rate=self.train_rate,
            log_train=log1p(self.train_n),
            log_counter=log1p(self.counter),
            log_trials=log(self.trial),
            final=int(self.last_hit),
        )


@dataclass
class Trial:
    plan: Plan
    born: int
    number: int
    train_n: int
    train_rate: float
    outcomes: list[bool] = field(default_factory=list)
    last: Cue | None = None
    mass: float = 0
    good: float = 0
    exact: int = 0
    separated: int = 0
    margin: float = 0

    def record(self, fact, history, manual_count, streak):
        cue = fact.cue
        if cue.day <= self.born or (self.last and self.last.day >= cue.day):
            raise ValueError("training days cannot verify their rule")
        hit = self.plan.hit(fact.evidence)
        self.outcomes.append(hit)
        similar = near(cue, self.last)
        self.separated += int(not similar)
        w = 0.35 if similar else 1.0
        decay = 0.5 ** ((cue.day - self.last.day) / 21) if self.last else 1
        self.mass = self.mass * decay + w
        self.good = self.good * decay + hit * w
        self.exact += int(hit and fact.evidence.chosen.target == self.plan.rule.target)
        self.margin += min(8, abs(cue.indoor - self.plan.rule.target))
        self.last = cue
        n = len(self.outcomes)
        recent = self.outcomes[-3:]
        counter = sum(self.plan.fires(f.cue) and not self.plan.hit(f.evidence) for f in history)
        return Point(
            cue.day,
            self.plan,
            self.born,
            self.number,
            n,
            sum(self.outcomes),
            self.exact,
            hit,
            self.mass,
            self.good,
            sum(recent) / len(recent),
            self.separated / n,
            self.margin / n,
            self.train_n,
            self.train_rate,
            counter,
            manual_count,
            streak,
        )


class Tracker:
    def __init__(self, generator: Generator):
        self.generator = generator
        self.history = []
        self.day = -1
        self.trial = None
        self.trials = self.starts = self.streak = 0

    def close(self, day: int, cue: Cue | None, outcome: Observation) -> Point | None:
        if day <= self.day or (cue and cue.day != day):
            raise ValueError("unordered or duplicate evening")
        self.day = day
        if not outcome.natural:
            return None
        if cue is None:
            raise ValueError("no opportunity")
        last = self.history[-1] if self.history else None
        if not outcome.chosen.on:
            self.streak = 0
        elif last and last.evidence.chosen == outcome.chosen and near(cue, last.cue):
            self.streak += 1
        else:
            self.streak = 1
        self.starts += int(outcome.chosen.on)
        fact = Fact(cue, outcome)
        self.history = [f for f in self.history if day - f.day < 35] + [fact]
        trial = self.trial
        result = None
        if trial and day - trial.born > 42:
            trial = self.trial = None
        if trial and trial.plan.fires(cue):
            result = trial.record(fact, self.history, self.starts, self.streak)
            if trial.outcomes[-3:].count(False) >= 2:
                self.trial = None
        elif trial and outcome.chosen.on and day - (trial.last.day if trial.last else trial.born) >= 10:
            self.trial = None
        if self.trial is None:
            plan = self.generator.propose(self.history)
            if plan:
                fit = [plan.hit(f.evidence) for f in self.history if plan.fires(f.cue)]
                self.trials += 1
                self.trial = Trial(plan, day, self.trials, len(fit), sum(fit) / len(fit) if fit else 0)
        return result
