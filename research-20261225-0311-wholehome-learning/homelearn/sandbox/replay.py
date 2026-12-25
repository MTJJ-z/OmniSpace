"""Paired forward execution. Hidden wishes drive the plant but never become policy observations."""

from dataclasses import dataclass

import numpy as np
import pyarrow.parquet as pq

from homelearn.contracts import DAY, OFF, STEP_MIN, Action, Home, Mode, Origin
from homelearn.features.catalog import VOCABULARY
from homelearn.labels import SETTLE
from homelearn.observations import Timeline
from homelearn.prepare import path_at
from homelearn.runtime import read
from homelearn.sandbox.person import Reviewer
from homelearn.service.engine import Service
from homelearn.service.types import MASKED, UNKNOWN, Cue, Observation, Signal
from homelearn.storage import Public
from homelearn.studies.windows import History
from homelearn.world.house import Profile
from homelearn.world.plant import HORIZON, operate
from homelearn.world.resident import Evening


@dataclass
class Household:
    public: Public
    panel: History
    profile: Profile
    cases: list[Evening]
    free: np.ndarray
    kwh: np.ndarray
    masks: Timeline

    @classmethod
    def load(cls, cohort, index):
        key = cohort.key(index)
        folder = cohort.path / "sealed" / key
        public = Public.for_home(cohort, index)
        profile = read(folder / "profile.json")["profile"]
        profile["home"] = Home(**profile["home"])
        profile = Profile(**profile)
        outcomes = pq.read_table(folder / "outcomes.parquet", use_threads=False)
        free = np.array(outcomes["free"].to_pylist())
        cases = []
        for row in outcomes.drop_columns(["free", "natural_kwh", "natural_reach"]).to_pylist():
            act = Action(Mode(row.pop("mode")), row.pop("target"))
            cases.append(Evening(wish=act, **row))
        log = Timeline.load(
            public,
            {"home.gateway.ac_log", "home.tariff.price", "home.meter.rolling30", "bedroom.air.wall"},
        )
        return cls(
            public,
            History.load(path_at(cohort, index)),
            profile,
            cases,
            free,
            outcomes["natural_kwh"].to_numpy(),
            log,
        )


def command_observation(events, tick, logs: Timeline):
    # Decisions are never validated by the system's own resulting telemetry.
    window = slice(tick + 1, tick + 4)
    deadline = tick + 3 + SETTLE
    if not (
        (logs.unpack("home.gateway.ac_log")[window] == 1) & (logs.received[window] <= deadline)
    ).all():
        return UNKNOWN
    user = [
        e
        for e in events
        if tick < e.tick <= tick + 3
        and e.source == Origin.PERSON
        and e.member == "P1"
        and max(e.received, logs.received[e.tick]) <= deadline
    ]
    switched = next((e for e in user if e.attribute == "mode"), None)
    if not switched:
        return MASKED
    if switched.value == Mode.OFF:
        return Observation(Signal.QUICK_STOP)
    setting = next((e for e in user if e.tick == switched.tick and e.attribute == "target"), None)
    if not setting:
        return UNKNOWN
    return Observation(Signal.ADJUST, Action(Mode(switched.value), int(setting.value)))


def natural(panel, day):
    if panel["start"][day] == 0:
        return Observation(Signal.QUIET)
    if panel["start"][day] == 1 and np.isfinite(panel["setpoint"][day]):
        return Observation(
            Signal.MANUAL,
            Action(Mode.HEAT if panel["mode"][day] else Mode.COOL, int(panel["setpoint"][day])),
        )
    return UNKNOWN


def cue_for(panel, day, spent, wall_change=0.0):
    if panel["eligibility"][day] != "eligible":
        return None
    features = {k: float(panel[k][day]) for k in VOCABULARY}
    features["wall"] = round(features["wall"] + wall_change, 1)
    features["spend"] += spent
    features["pressure"] = features["spend"] / max(1.0, features["budget"])
    return Cue(day, int(panel["tick"][day]), features)


class Carry:
    """Corrections to the observed rolling bill and wall sensor from previous automatic runs."""

    def __init__(self, house):
        at = house.panel.data["tick"].clip(0)
        snapshot = house.masks.snapshot(at)
        self.bill_at = at - np.nan_to_num(
            snapshot.latest("home.meter.rolling30", with_age=True)[1]
        ).astype(int)
        self.wall_at = at - np.nan_to_num(snapshot.latest("bedroom.air.wall", with_age=True)[1]).astype(
            int
        )
        self.price = house.masks.unpack("home.tariff.price")
        self.changes = np.zeros(len(self.price))
        self.thermal = np.zeros(len(self.price))

    def update(self, e, free, response):
        original = operate(e, free, OFF)
        window = slice(e.tick + 1, e.tick + 1 + HORIZON)
        self.changes[window] = (
            (np.array(response.power) - np.array(original.power)) * self.price[window] * STEP_MIN / 60000
        )
        self.thermal[window] = np.array(response.temperature) - np.array(original.temperature)
        end = min(len(self.thermal), window.stop + 48)
        self.thermal[window.stop : end] = self.thermal[window.stop - 1] * 0.918 ** np.arange(
            1, end - window.stop + 1
        )
        return float(self.changes[window].sum())

    def at(self, day):
        b = self.bill_at[day] + 1
        w = self.wall_at[day] + 1
        spent = self.changes[max(0, b - 30 * DAY) : b].sum()
        tail = self.thermal[max(0, w - 4 * DAY) : w]
        wall = 0.032 * (tail[::-1] @ (0.968 ** np.arange(len(tail))))
        return float(spent), float(wall)


def replay(house: Household, service: Service):
    if house.profile.home.id != service.household:
        raise ValueError("household mismatch")
    reviewer = Reviewer(house.profile)
    panel = house.panel.data
    days = []
    feedback = []
    carry = Carry(house)
    for day, e in enumerate(house.cases):
        # Evening episodes reset thermally overnight. The rolling bill carries intervention effects forward.
        cue = cue_for(panel, day, *carry.at(day))
        decision = service.begin(day, cue)
        extra = 0.0
        kwh = float(house.kwh[day])
        if decision.action.on:
            response = operate(e, house.free[day], decision.action)
            signal = command_observation(response.events, cue.tick, house.masks)
            extra = carry.update(e, house.free[day], response)
            kwh = response.kwh
            feedback.append(
                {
                    "day": day,
                    "tick": cue.tick,
                    "temperature": response.temperature,
                    "power": response.power,
                    "mode": response.modes,
                    "target": response.targets,
                }
            )
        else:
            signal = natural(panel, day) if cue else UNKNOWN
        offer = service.observe(signal)
        stats = service.trial.summary(day) if service.trial else {}
        choice = reviewer.choose(e, service.active, offer, service.changes)
        service.review(choice)
        days.append(
            {
                "day": day,
                "tick": cue.tick if cue else -1,
                "eligible": bool(cue),
                "version": decision.applied,
                "action": decision.action.mode.value,
                "target": decision.action.target,
                "trial": decision.evaluated,
                "candidate": decision.shadow.mode.value,
                "candidate_target": decision.shadow.target,
                "origin": signal.kind.value,
                "known_mode": signal.chosen.mode.value if signal.identified else None,
                "known_target": signal.chosen.target,
                "offer": bool(offer),
                "reply": choice.value if choice else None,
                "next_version": service.active.number if service.active else None,
                "tested": stats.get("predicted"),
                "precision": stats.get("precision"),
                "adoption": service.adoption,
                "kwh": kwh,
                "extra_cost": extra,
            }
        )
    return days, feedback
