"""One eligible evening decision per day. Action and sustained-response labels have separate clocks."""

from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from homelearn.contracts import AC, DAY, STEP_MIN, Mode, Origin, Task
from homelearn.observations import Timeline

START_SLOT = 99
LAST_SLOT = 124
OBSERVE = 3
MAX_RUN = 19
SETTLE = 4
WATCH = {
    "home.occupancy.bedroom_entry",
    "home.occupancy.p1",
    "home.gateway.ac_log",
    "bedroom.air.temp",
    "bedroom.thermometer.temp",
    AC + ".on",
}
SUPERVISED = (Task.START, Task.MODE, Task.TEMP, Task.MINUTES, Task.REACH)


@dataclass
class Opportunities:
    ticks: np.ndarray
    reason: np.ndarray

    @property
    def eligible(self):
        return self.reason == "eligible"


def triggers(data: Timeline):
    pulses = data.unpack("home.occupancy.bedroom_entry")
    grid = np.arange(data.size)
    slot = grid % DAY
    possible = (pulses == 1) & (slot >= START_SLOT) & (slot <= LAST_SLOT) & (data.received == grid)
    matrix = possible.reshape(-1, DAY)
    exists = matrix.any(axis=1)
    ticks = matrix.argmax(axis=1) + np.arange(data.days) * DAY
    ticks[~exists] = -1
    snapshot = data.snapshot(ticks.clip(0))
    temp, _, conflict = snapshot.temperature
    # A second entry must not become a false negative when the original cue was delayed or lost.
    width = LAST_SLOT - START_SLOT + 1
    prior = np.arange(1, width) <= (ticks % DAY - START_SLOT)[:, None]
    edges = snapshot.history("home.occupancy.bedroom_entry", width)[:, 1:]
    zones = snapshot.history("home.occupancy.p1", width)[:, 1:]
    uncertain = (edges == 1) | (zones == 1) | (~np.isfinite(edges) & ~np.isfinite(zones))
    unconfirmed = (prior & uncertain).any(axis=1)
    reason = np.select(
        [
            ~exists,
            unconfirmed,
            snapshot.latest("home.occupancy.p1", 0) != 1,
            snapshot.latest("home.gateway.ac_log", 0) != 1,
            snapshot.latest(AC + ".on", 0) != 0,
            conflict,
            ~np.isfinite(temp),
        ],
        [
            "no_live_entry",
            "prior_uncertain",
            "zone_unknown",
            "ac_offline",
            "not_confirmed_off",
            "conflict",
            "stale_temp",
        ],
        default="eligible",
    )
    return Opportunities(ticks, reason)


def observed(data: Timeline, activity, op: Opportunities):
    by_day = defaultdict(list)
    for ev in activity.to_pylist():
        if ev["object"] == AC:
            by_day[ev["tick"] // DAY].append(ev)
    labels = {task.value: np.full(data.days, np.nan) for task in SUPERVISED}
    status = op.reason.astype("<U26")
    reach_state = np.full(data.days, "unobserved", dtype="<U20")
    ready = np.full(data.days, -1, dtype=int)
    settled = np.full(data.days, -1, dtype=int)
    health = data.unpack("home.gateway.ac_log")
    air = data.unpack("bedroom.air.temp")
    state = data.unpack(AC + ".on")
    for day in np.flatnonzero(op.eligible):
        tick = int(op.ticks[day])
        window = tick + OBSERVE
        deadline = window + SETTLE
        watch = slice(tick + 1, window + 1)
        if not ((health[watch] == 1) & (data.received[watch] <= deadline)).all():
            status[day] = "lost_log"
            continue
        events = sorted(by_day[day], key=lambda e: e["tick"])
        in_window = [ev for ev in events if tick < ev["tick"] <= window and ev["received"] <= deadline]
        if any(e["source"] != Origin.PERSON or e["member"] != "P1" for e in in_window):
            status[day] = "intervened"
            continue
        starts = [
            e for e in in_window if e["attribute"] == "mode" and e["value"] in (Mode.HEAT, Mode.COOL)
        ]
        if not starts:
            # A complete no-action opportunity is a negative for starting, never a target temperature.
            if in_window or np.any(state[watch] == 1) or not np.any(state[watch] == 0):
                status[day] = "ambiguous_state"
                continue
            labels["start"][day] = 0.0
            status[day] = "no_start"
            ready[day] = deadline
            continue
        if len(starts) > 1:
            status[day] = "multiple_commands"
            continue
        first = starts[0]
        at = first["tick"]
        ready[day] = deadline
        labels["start"][day] = 1.0
        labels["mode"][day] = float(first["value"] == Mode.HEAT)
        status[day] = "start"
        wanted = [int(e["value"]) for e in in_window if e["attribute"] == "target" and e["tick"] == at]
        if len(wanted) != 1 or not 16 <= wanted[0] <= 30:
            status[day] = "missing_target"
            continue
        labels["setpoint"][day] = wanted[0]
        end = tick + MAX_RUN
        closure = end + SETTLE
        settled[day] = closure
        after = [ev for ev in events if at < ev["tick"] <= end and ev["received"] <= closure]
        stop = next((e for e in after if e["attribute"] == "mode" and e["value"] == Mode.OFF), None)
        if not stop or stop["source"] != Origin.PERSON or stop["member"] != "P1":
            reach_state[day] = "right_censored"
            continue
        until = stop["tick"]
        segment = slice(at, until + 1)
        if not ((health[segment] == 1) & (data.received[segment] <= closure)).all() or any(
            e["tick"] < until for e in after
        ):
            reach_state[day] = "interrupted"
            continue
        labels["duration"][day] = (until - at) * STEP_MIN
        reach_state[day] = "not_reached"
        for j in range(at, until):
            if not np.isfinite(air[j]):
                reach_state[day] = "sensor_gap"
                break
            if abs(air[j] - wanted[0]) <= 1.0:
                labels["reach"][day] = (j - at) * STEP_MIN
                reach_state[day] = "reached"
                break
    return {
        **labels,
        "label_status": status,
        "reach_state": reach_state,
        "start_ready": ready,
        "end_ready": settled,
    }
