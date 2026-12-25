from copy import deepcopy
from dataclasses import replace

import numpy as np
import pytest

from homelearn.contracts import AC, Action, Event, Mode, Origin
from homelearn.generate import generation_id
from homelearn.generate import one as generate_home
from homelearn.loop import Experiment, run_house
from homelearn.prepare import one as prepare_home
from homelearn.runtime import Cohort, signature
from homelearn.sandbox.replay import Carry, Household, command_observation
from homelearn.sandbox.verify import validate
from homelearn.service.types import Signal
from homelearn.world.plant import operate


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setattr("homelearn.runtime.RUNS", tmp_path)
    cohort = Cohort("test", 1, 365, 1209)
    generate_home((cohort, 0, generation_id(cohort)))
    prepare_home((cohort, 0, "test"))
    return Household.load(cohort, 0)


def test_full_year_independent_verifier_and_reproducible_trace(home):
    plan = Experiment.load("statistics")
    report, trace = run_house(home, plan)
    assert report["counts"]["actions"] > 0
    assert report["counts"]["adopted"] > 0
    assert contract_days(trace)
    assert signal_dates(trace)
    second, replay = run_house(home, plan)
    assert signature((report, trace)) == signature((second, replay))
    mutation = deepcopy(trace["days"])
    operated = next(r for r in mutation if r["action"] != "off")
    operated["origin"] = "manual"
    with pytest.raises(ValueError, match="automated action"):
        validate(mutation, trace["journal"], plan.gate, home.panel.data["indoor"])


def contract_days(trace):
    return all(r["eligible"] and r["version"] is not None for r in trace["days"] if r["action"] != "off")


def signal_dates(trace):
    return all(
        e["day"] > max(e["draft"]["origin_days"]) - 1
        for e in trace["journal"]
        if e["kind"] == "candidate"
    )


def test_early_stop_not_a_temperature_or_start_label(home):
    log = home.masks
    pulse = next(i for i in range(10, 1000) if (log.unpack("home.gateway.ac_log")[i : i + 4] == 1).all())
    event = Event(pulse + 3, pulse + 3, AC, "mode", "off", Origin.PERSON, "P1")
    assert command_observation([event], pulse, log).kind == Signal.QUICK_STOP
    assert command_observation([], pulse, log).kind == Signal.MASKED
    assert command_observation([replace(event, received=pulse + 20)], pulse, log).kind == Signal.MASKED


def test_causal_energy_and_wall_feedback(home):
    ix = next(
        i for i, e in enumerate(home.cases[:250]) if e.present and home.panel.data["tick"][i + 1] > 0
    )
    e = home.cases[ix]
    proposal = Action(Mode.COOL, 19) if e.wish.mode != Mode.COOL else Action(Mode.HEAT, 28)
    response = operate(e, home.free[ix], proposal)
    carry = Carry(home)
    extra = carry.update(e, home.free[ix], response)
    assert carry.at(ix) == (0, 0)
    assert abs(extra) > 0
    assert carry.at(ix + 1)[0] == pytest.approx(extra)
    assert carry.at(ix + 32)[0] == pytest.approx(0)
    assert np.isfinite(carry.at(ix + 1)[1])
