"""The user-facing scope is one named AC, one operating mode, one threshold and one target."""

from dataclasses import dataclass
from enum import StrEnum
from math import isfinite
from typing import Protocol

from homelearn.contracts import AC, DAY, OFF, Action, Mode
from homelearn.features.catalog import VOCABULARY


@dataclass(frozen=True, slots=True)
class Gate:
    min_days: int = 15
    validation_days: int = 7
    minimum_predictions: int = 6
    min_precision: float = 0.80
    min_effective: float = 4.0
    half_life: int = 21
    expiry: int = 31
    reconsider: int = 7
    rejection_pause: int = 21
    stop_pause: int = 45
    update_gain: float = 1.0
    min_specific_days: int = 15
    max_age: int = 180
    accuracy_tolerance: int = 1

    def __post_init__(self):
        if (
            self.min_days < 1
            or self.min_specific_days < 1
            or self.validation_days < 1
            or self.expiry < self.validation_days
        ):
            raise ValueError("invalid evidence window")
        if self.minimum_predictions < 1 or self.min_effective < 1 or not 0 < self.min_precision <= 1:
            raise ValueError("invalid prediction gate")
        if min(self.half_life, self.reconsider, self.rejection_pause, self.stop_pause, self.max_age) < 1:
            raise ValueError("positive periods required")


@dataclass(frozen=True, slots=True)
class Cue:
    day: int
    tick: int
    fields: dict[str, float]

    def __post_init__(self):
        if self.day < 0 or self.tick // DAY != self.day:
            raise ValueError("wrong decision day")
        if not self.fields.keys() <= VOCABULARY.keys() or not isfinite(
            self.fields.get("indoor", float("nan"))
        ):
            raise ValueError("only known fields and a valid indoor observation are allowed")

    @property
    def indoor(self):
        return self.fields["indoor"]


@dataclass(frozen=True, slots=True)
class Rule:
    mode: Mode
    trigger: int
    target: int
    device: str = AC

    def __post_init__(self):
        if self.device != AC or self.mode == Mode.OFF or type(self.trigger) is not int:
            raise ValueError("unsupported service scope")
        Action(self.mode, self.target)
        if not (8 <= self.trigger <= 42 and (self.trigger - self.target) * self.direction >= 1):
            raise ValueError("inconsistent action")

    @property
    def direction(self):
        return 1 if self.mode == Mode.COOL else -1

    def action(self, cue: Cue | None):
        if cue and (cue.indoor - self.trigger) * self.direction >= 0:
            return Action(self.mode, self.target)
        return OFF

    def differs(self, old):
        return (
            old is None
            or old.mode != self.mode
            or self.target != old.target
            or abs(self.trigger - old.trigger) >= 2
        )


class Signal(StrEnum):
    MANUAL = "manual"
    QUIET = "no_start"
    ADJUST = "adjust"
    QUICK_STOP = "quick_stop"
    MASKED = "policy_only"
    UNKNOWN = "unobserved"


@dataclass(frozen=True, slots=True)
class Observation:
    kind: Signal
    chosen: Action = OFF

    def __post_init__(self):
        if not isinstance(self.kind, Signal) or self.chosen.on != (
            self.kind in (Signal.MANUAL, Signal.ADJUST)
        ):
            raise ValueError("action incompatible with provenance")

    @property
    def natural(self):
        return self.kind in (Signal.MANUAL, Signal.QUIET)

    @property
    def identified(self):
        return self.natural or self.kind == Signal.ADJUST


UNKNOWN = Observation(Signal.UNKNOWN)
MASKED = Observation(Signal.MASKED)


@dataclass(frozen=True, slots=True)
class Fact:
    cue: Cue
    evidence: Observation

    @property
    def day(self):
        return self.cue.day


@dataclass(frozen=True, slots=True)
class Draft:
    rule: Rule
    trained_through: int
    natural_days: int
    settings: int
    method: str
    inputs: tuple[str, ...]
    origin_days: tuple[int, ...]
    fallbacks: tuple[str, ...] = ()


class Proposer(Protocol):
    def propose(
        self, facts: list[Fact], day: int, gate: Gate, active: Rule | None = None
    ) -> Draft | None: ...


class Choice(StrEnum):
    ACCEPT = "accept"
    DECLINE = "decline"
    UPDATE = "accept_update"
    KEEP = "reject_update"
    STOP = "reject_original"
    DISABLE = "disable"


@dataclass(frozen=True, slots=True)
class Version:
    number: int
    rule: Rule
    approved: int


@dataclass(frozen=True, slots=True)
class Offer:
    day: int
    rule: Rule
    replaces: int | None
    prediction: dict


@dataclass(frozen=True, slots=True)
class Decision:
    day: int
    applied: int | None
    action: Action
    shadow: Action
    evaluated: int | None
