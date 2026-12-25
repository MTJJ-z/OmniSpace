"""Adversarial clock, consent and intervention tests. No trained models are needed."""

import ast
from dataclasses import replace

import pytest

from homelearn.contracts import DAY, OFF, Action, Mode
from homelearn.runtime import ROOT
from homelearn.service.engine import Service
from homelearn.service.evidence import Trial
from homelearn.service.policy import Builder
from homelearn.service.types import (
    MASKED,
    UNKNOWN,
    Choice,
    Cue,
    Draft,
    Fact,
    Gate,
    Observation,
    Rule,
    Signal,
)

COOL = Action(Mode.COOL, 25)
SET = Observation(Signal.MANUAL, COOL)
FIRST = Rule(Mode.COOL, 28, 25)
SECOND = Rule(Mode.COOL, 28, 23)
SMALL = Gate(
    min_days=2,
    min_specific_days=2,
    validation_days=2,
    minimum_predictions=2,
    min_effective=1.25,
    reconsider=1,
    update_gain=0.5,
    rejection_pause=2,
    stop_pause=3,
)


def cue(day, temp=30):
    return Cue(day, day * DAY + 105, {"indoor": float(temp)})


def draft(rule=FIRST, day=1):
    return Draft(rule, day, 2, 2, "fixed", ("indoor",), (day - 1, day))


class TwoVersions:
    def propose(self, facts, day, gate, active=None):
        if len(facts) < 2:
            return None
        return draft(FIRST if active is None else SECOND, day)


def setup():
    service = Service("a", TwoVersions(), SMALL)
    for i in range(4):
        decision = service.begin(i, cue(i))
        assert decision.action == OFF
        offer = service.observe(SET)
        if i == 3:
            assert offer and not service.active
            with pytest.raises(ValueError):
                service.review(Choice.UPDATE)
            service.review(Choice.ACCEPT)
            assert service.adoption == 1.0
        else:
            assert offer is None
            service.review(None)
    return service


@pytest.mark.parametrize(
    ("choice", "number"), [(Choice.KEEP, 1), (Choice.STOP, None), (Choice.UPDATE, 2)]
)
def test_update_choices_and_no_early_execution(choice, number):
    service = setup()
    for i in range(4, 7):
        decision = service.begin(i, cue(i))
        assert decision.action == COOL
        assert decision.applied == 1
        with pytest.raises(ValueError, match="masks"):
            service.observe(SET)
        offer = service.observe(Observation(Signal.ADJUST, Action(Mode.COOL, 23)))
        if i == 6:
            assert offer.replaces == 1 and offer.prediction["adjustments"] == 2
            service.review(choice)
        else:
            assert offer is None
            service.review(None)
    assert service.adoption == (1 if choice == Choice.UPDATE else 0.5)
    decision = service.begin(7, cue(7))
    assert decision.applied == number
    assert (
        decision.action
        == {Choice.KEEP: COOL, Choice.STOP: OFF, Choice.UPDATE: Action(Mode.COOL, 23)}[choice]
    )


def test_silence_and_stop_cannot_validate_update():
    service = setup()
    for i in range(4, 12):
        service.begin(i, cue(i))
        assert service.observe(MASKED) is None
        service.review(Choice.DISABLE if i == 11 else None)
        assert not service.trial or not service.trial.items
    assert not service.active
    assert service.offers == 1
    assert service.begin(12, cue(12)).action == OFF
    with pytest.raises(ValueError):
        service.observe(MASKED)
    service.observe(UNKNOWN)
    service.review(None)
    with pytest.raises(ValueError):
        service.review(None)


def test_evidence_is_external_future_scoped_and_deduplicated():
    t = Trial(draft(), None, SMALL)
    with pytest.raises(ValueError):
        t.observe(Fact(cue(1), SET))
    t.observe(Fact(cue(2), SET))
    t.observe(Fact(cue(2), SET))
    assert t.summary(3)["matched"] == 1
    with pytest.raises(ValueError):
        t.observe(Fact(cue(2), Observation(Signal.QUIET)))
    t.observe(Fact(cue(3), Observation(Signal.QUIET)))
    assert t.summary(3)["counter"] > t.summary(3)["support"]
    assert not t.summary(3)["ready"]
    assert t.summary(99)["support"] < t.summary(3)["support"]
    with pytest.raises(ValueError):
        t.summary(2)
    assert t.observe(Fact(cue(4), MASKED)) is None
    assert t.observe(Fact(cue(5), Observation(Signal.ADJUST, COOL))) is None
    assert t.observe(Fact(cue(6), Observation(Signal.QUICK_STOP))) is None


def test_admission_requires_15_distinct_mode_days_then_future_evidence():
    policy = Service("a", Builder())
    for day in range(22):
        result = policy.begin(day, cue(day))
        assert not result.action.on
        offer = policy.observe(SET)
        assert bool(offer) == (day == 21)
        policy.review(Choice.ACCEPT if offer else None)
        if day < 14:
            assert not policy.trial
        elif day < 21:
            assert policy.trial.draft.settings == 15
            assert all(key > 14 for key in policy.trial.items)
    assert policy.begin(22, cue(22)).action == COOL
    assert policy.versions[0].approved == 21
    with pytest.raises(ValueError):
        Builder().propose([Fact(cue(0), SET)] * 15, 15, Gate())


def test_guardrails():
    with pytest.raises(ValueError):
        Cue(0, 105, {"indoor": 21, "activation": 1})
    with pytest.raises(ValueError):
        replace(FIRST, device="living.ac")
    with pytest.raises(ValueError):
        replace(FIRST, target=30)
    with pytest.raises(ValueError):
        Service("a", TwoVersions()).begin(1, cue(1))


def test_learning_boundary_has_no_simulator_dependencies():
    for area in ("service", "features", "models"):
        for path in (ROOT / "homelearn" / area).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mods = (
                        [node.module]
                        if isinstance(node, ast.ImportFrom)
                        else [a.name for a in node.names]
                    )
                    for name in mods:
                        assert not name.startswith(
                            ("homelearn.world", "homelearn.sandbox", "homelearn.audit")
                        )
