import pytest

from homelearn.generate import generation_id
from homelearn.generate import one as generate_home
from homelearn.loop import Experiment, run_house
from homelearn.prepare import one as prepare_home
from homelearn.reports.branches import OPTIONS, branch, describe
from homelearn.runtime import signature
from homelearn.sandbox.replay import Household
from homelearn.service.types import Choice
from homelearn.storage import settings


def test_trial_can_be_forked_without_changing_prior_approved_actions(monkeypatch, tmp_path):
    monkeypatch.setattr("homelearn.runtime.RUNS", tmp_path)
    cohort = settings("year")
    index = 483
    generate_home((cohort, index, generation_id(cohort)))
    prepare_home((cohort, index, "test"))
    home = Household.load(cohort, index)
    plan = Experiment.load("statistics")
    _, reference = run_house(home, plan)
    day = next(r["day"] for r in reference["days"] if r["reply"] == Choice.UPDATE)
    fingerprint = signature(reference)
    results = {}
    for reply in OPTIONS:
        alternative = branch(home, plan, reference, day, reply)
        assert alternative["days"][:day] == reference["days"][:day]
        results[reply] = describe(alternative, day)
        assert results[reply]["daily"][0]["day"] == day + 2
    assert signature(reference) == fingerprint == results[Choice.UPDATE]["digest"]
    assert results[Choice.UPDATE]["next_version"] == reference["days"][day]["next_version"]
    assert results[Choice.KEEP]["next_version"] == reference["days"][day]["version"]
    assert results[Choice.STOP]["next_version"] is None
    assert results[Choice.STOP]["actions"] == 0
    assert len({r["digest"] for r in results.values()}) == 3
    with pytest.raises(ValueError, match="update"):
        branch(home, plan, reference, 0, Choice.KEEP)
