import numpy as np
import pytest

from homelearn.agent.discover import clean
from homelearn.agent.novel import menus
from homelearn.features.catalog import VOCABULARY
from homelearn.features.formula import Formula, Recipe
from homelearn.runtime import read
from homelearn.studies.feature_test import FEATURE_BOOK, inputs_for
from homelearn.studies.summary import interval, reliability


def test_only_observations_no_interpreter():
    for name in ("wish", "start", "setpoint", "member", "tomorrow", "__import__('os')"):
        with pytest.raises(ValueError):
            Formula("mean", name, "indoor")
        with pytest.raises(ValueError):
            Recipe((name,))
    assert "oracle" not in VOCABULARY
    with pytest.raises(ValueError):
        Formula("eval", "outdoor", "indoor")
    with pytest.raises(ValueError):
        Formula("distance", "indoor", "__import__")
    with pytest.raises(ValueError):
        Formula("diff", "indoor", "indoor")
    with pytest.raises(ValueError):
        Recipe(("indoor", "indoor"))


def test_formula_syntax_and_generated_inputs():
    data = {k: np.arange(3, dtype=float) + 20 for k in VOCABULARY}
    f = Formula("below", "indoor", "21")
    np.testing.assert_equal(f.compute(data), [1, 0, 0])
    rec, invalid = clean(
        {
            "fields": ["indoor", "indoor", "hidden"],
            "derived": [{"op": "eval", "left": "indoor", "right": "24"}],
        }
    )
    assert len(invalid) == 3 and rec.names == ("indoor",)
    seen = Formula("above", "indoor", "22")
    assert not any(seen in candidates.values() for candidates in menus([seen]).values())
    book = read(FEATURE_BOOK)
    for task in book["tasks"]:
        menus_for_task = inputs_for(book, task)
        assert "oracle" not in menus_for_task
        for recipe in menus_for_task.values():
            assert Recipe.load(recipe.dump()) == recipe
            assert recipe.matrix(data).shape == (3, len(recipe.names))


def test_paired_confidence_and_calibration():
    assert interval([1]) == [None, None]
    assert interval([0, 0, 0]) == [0, 0]
    assert interval([-1, 0, 1]) == interval([-1, 0, 1])
    values = reliability(np.array([[0, 1], [0, 1]]), np.array([[0.2, 0.8], [0.2, 0.8]]))
    assert values["ece"] == pytest.approx(0.2)
    assert values["brier"] == pytest.approx(0.04)
    assert values["balanced"] == 1
