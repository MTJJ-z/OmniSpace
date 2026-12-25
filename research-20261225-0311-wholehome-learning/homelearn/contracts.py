"""Shared public domain types. Time is local simulator time, with day and tick zero based."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

STEP_MIN = 10
DAY = 24 * 60 // STEP_MIN
AC = "bedroom.ac"


class Origin(StrEnum):
    PERSON = "person"
    CONTROL = "policy"
    DEVICE = "device"
    ENVIRONMENT = "environment"


class Mode(StrEnum):
    OFF = "off"
    COOL = "cool"
    HEAT = "heat"


@dataclass(frozen=True, slots=True)
class Action:
    mode: Mode
    target: int | None = None

    def __post_init__(self):
        if not isinstance(self.mode, Mode):
            raise TypeError("unknown operating mode")
        if self.mode == Mode.OFF:
            if self.target is not None:
                raise ValueError("off has no setpoint")
        elif type(self.target) is not int or not 16 <= self.target <= 30:
            raise ValueError("invalid AC setpoint")

    @property
    def on(self):
        return self.mode != Mode.OFF


OFF = Action(Mode.OFF)


@dataclass(frozen=True, slots=True)
class Home:
    id: str
    people: int
    area: int
    level: int
    orientation: str
    devices: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Event:
    tick: int
    received: int
    object_id: str
    attribute: str
    value: float | str
    source: Origin
    member: str | None = None

    def __post_init__(self):
        if self.received < self.tick or self.tick < 0:
            raise ValueError("invalid observation clock")
        if self.source != Origin.PERSON and self.member:
            raise ValueError("cannot assign device telemetry to a resident")


class Kind(StrEnum):
    REG = "regression"
    CLF = "classification"


class Task(StrEnum):
    START = "start"
    MODE = "mode"
    TEMP = "setpoint"
    MINUTES = "duration"
    REACH = "reach"
    ADOPT = "adopt"

    @property
    def kind(self):
        return Kind.CLF if self in (Task.START, Task.MODE, Task.ADOPT) else Kind.REG


class Predictor(Protocol):
    """Train inputs and queries are supplied separately. Binary probability or continuous value."""

    def predict(self, x, y, query, kind: Kind): ...
