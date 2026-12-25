"""Only the decision table crosses this boundary, never simulation truth."""

from dataclasses import dataclass
from math import isfinite, nan
from pathlib import Path

import pyarrow.parquet as pq
from homelearn.contracts import DAY, Action, Mode
from homelearn.labels import LAST_SLOT, OBSERVE, SETTLE, START_SLOT
from homelearn.service.types import UNKNOWN, Cue, Observation, Signal

REQUIRED = ("day", "tick", "indoor", "start_ready", "start", "mode", "setpoint")
EXTRA = (
    "guests",
    "temp_age",
    "exercise",
    "workday",
    "showering",
    "living",
    "price",
    "humidity",
    "outdoor",
    "tv",
    "window",
    "people",
)
QUIET = Observation(Signal.QUIET)


@dataclass(frozen=True, slots=True)
class Evening:
    day: int
    cue: Cue | None
    result: Observation
    # A known start without a target can be evaluated separately, never as a joint miss.
    started: bool | None
    mode: Mode | None


def finite(value):
    return value is not None and isfinite(value)


def parse(row, index):
    if row["day"] != index:
        raise ValueError("require one ordered row per calendar day starting at 0")
    tick = row["tick"]
    eligible = (
        row.get("eligibility") == "eligible"
        if "eligibility" in row
        else finite(tick) and tick >= 0 and finite(row["indoor"])
    )
    cue = None
    if eligible:
        if (
            not finite(tick)
            or tick != int(tick)
            or tick // DAY != index
            or not START_SLOT <= tick % DAY <= LAST_SLOT
        ):
            raise ValueError("invalid entry time")
        fields = {k: float(row[k]) if finite(row.get(k)) else nan for k in ("indoor", *EXTRA)}
        cue = Cue(index, int(tick), fields)
    status = row.get("label_status")
    if (
        not cue
        or not finite(row["start"])
        or status not in (None, "start", "no_start", "missing_target")
    ):
        return Evening(index, cue, UNKNOWN, None, None)
    ready = row["start_ready"]
    if not finite(ready) or ready < 0:
        return Evening(index, cue, UNKNOWN, None, None)
    if ready != tick + OBSERVE + SETTLE:
        raise ValueError("label must be available at the original end of observation and settlement")
    if row["start"] == 0:
        if finite(row["mode"]) or finite(row["setpoint"]) or status not in (None, "no_start"):
            raise ValueError("conflicting no-start")
        return Evening(index, cue, QUIET, False, None)
    if row["start"] != 1 or status == "no_start":
        raise ValueError("conflicting start")
    if not finite(row["mode"]):
        return Evening(index, cue, UNKNOWN, True, None)
    if row["mode"] not in (0, 1):
        raise ValueError("mode must be cooling 0 or heating 1")
    mode = Mode.HEAT if row["mode"] else Mode.COOL
    target = row["setpoint"]
    if not finite(target) or status == "missing_target":
        return Evening(index, cue, UNKNOWN, True, mode)
    if target != int(target):
        raise ValueError("non-integral target")
    action = Action(mode, int(target))
    return Evening(index, cue, Observation(Signal.MANUAL, action), True, mode)


def read_home(path: Path):
    file = pq.ParquetFile(path)
    names = set(file.schema_arrow.names)
    if not names.issuperset(REQUIRED):
        raise ValueError(f"missing columns: {set(REQUIRED) - names}")
    columns = [*REQUIRED, *(c for c in (*EXTRA, "label_status", "eligibility") if c in names)]
    rows = file.read(columns=columns, use_threads=False).to_pylist()
    return [parse(row, index) for index, row in enumerate(rows)]
