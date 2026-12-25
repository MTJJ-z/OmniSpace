"""Prequential evidence with provenance, per-day de-duplication and discounting."""

from dataclasses import dataclass

from homelearn.contracts import OFF, Action
from homelearn.service.types import Draft, Fact, Gate, Rule, Signal


@dataclass(frozen=True, slots=True)
class Item:
    day: int
    source: Signal
    weight: float
    proposed: Action
    current: Action
    observed: Action
    supports: bool | None
    advantage: float


def penalty(pred: Action, truth: Action):
    if pred.mode != truth.mode:
        return 1.5 if pred.on else 1.0
    return min(1.0, abs(pred.target - truth.target) / 2) if pred.on else 0.0


def assess(fact: Fact, rule: Rule, old: Rule | None, gate: Gate):
    source = fact.evidence.kind
    if not fact.evidence.identified:
        return None
    observed = fact.evidence.chosen
    new = rule.action(fact.cue)
    current = old.action(fact.cue) if old else OFF
    if not current.on and not new.on:
        return None
    supports = None
    if new.on:
        supports = bool(
            new.mode == observed.mode and abs(new.target - observed.target) <= gate.accuracy_tolerance
        )
    # An explicit adjustment identifies the requested setting given an ongoing intervention.
    # It does not reveal whether the resident would have started an idle appliance.
    if source == Signal.ADJUST and (
        not new.on
        or not old
        or old.mode != rule.mode
        or old.trigger != rule.trigger
        or observed.mode != rule.mode
    ):
        return None
    weight = 1.0 if source != Signal.ADJUST else 0.8
    if fact.cue.fields.get("guests", 0) > 0:
        weight *= 0.8
    if fact.cue.fields.get("temp_age", 0) > 0:
        weight *= 0.9
    advantage = penalty(current, observed) - penalty(new, observed)
    return Item(fact.day, source, weight, new, current, observed, supports, advantage)


class Trial:
    def __init__(self, draft: Draft, old: Rule | None, gate: Gate):
        self.draft = draft
        self.old = old
        self.gate = gate
        self.items: dict[int, Item] = {}

    def observe(self, fact: Fact):
        if fact.day <= self.draft.trained_through:
            raise ValueError("a training day cannot validate its own hypothesis")
        item = assess(fact, self.draft.rule, self.old, self.gate)
        if item is not None:
            if fact.day in self.items and self.items[fact.day] != item:
                raise ValueError("conflicting independent observations")
            self.items[fact.day] = item
        return item

    def summary(self, day):
        if day < self.draft.trained_through or (self.items and max(self.items) > day):
            raise ValueError("future evidence")
        g = self.gate
        age = day - self.draft.trained_through
        good = bad = squared = advantage = 0.0
        total = raw = adjustments = 0
        for item in self.items.values():
            w = item.weight * 0.5 ** ((day - item.day) / g.half_life)
            advantage += item.advantage * w
            if item.supports is None:
                continue
            total += 1
            raw += item.supports
            adjustments += item.source == Signal.ADJUST
            squared += w * w
            if item.supports:
                good += w
            else:
                bad += w
        mass = good + bad
        effective = (mass * mass / squared) if squared else 0.0
        rate = good / mass if mass else None
        ready = bool(
            age >= g.validation_days
            and total >= g.minimum_predictions
            and effective >= g.min_effective
            and mass >= g.min_effective
            and rate >= g.min_precision
            and (not self.old or advantage >= g.update_gain)
        )
        return {
            "age": age,
            "predicted": total,
            "matched": raw,
            "adjustments": adjustments,
            "support": good,
            "counter": bad,
            "effective": effective,
            "precision": rate,
            "advantage": advantage,
            "ready": ready,
        }
