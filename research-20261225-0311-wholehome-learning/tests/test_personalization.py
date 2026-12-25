from dataclasses import replace

import numpy as np
import pytest

from homelearn.contracts import Task
from homelearn.reports.personalization import Block, Population, compare, offset


def test_reference_includes_all_ties_at_last_neighbor():
    x = np.array([24.5, 25.5, 23.0])
    y = np.array([23, 26, 25])
    model = Population(x, y, Task.TEMP, 1)
    assert model.forecast(np.array([25.0, 23.2])).tolist() == [24.5, 25]
    assert offset(model, x[:1], np.array([26]), 5) == 0.5
    with pytest.raises(ValueError, match="grid"):
        model.forecast(np.array([25.475]))


def test_personalization_predictions_do_not_consume_actual_future_choices():
    population = Population(np.array([25.0, 27.0]), np.array([0, 1]), Task.START, 2)
    h = Block("A", np.full(15, 26.0), np.ones(15), np.full(14, 26.0), np.ones(14), np.ones(14))
    b = replace(h, name="B", train_y=np.zeros(15))
    plan = {"personal_history": [1, 5, 15], "prior_weight": 5}

    def predicted(a):
        return {
            (r["home"], r["method"], r["n"]): r["prediction"] for r in compare(population, [a, b], plan)
        }

    values = predicted(h)
    assert values == predicted(replace(h, actual=np.zeros(14)))
    assert values["A", "adjusted", 15] == [0.875] * 14
    assert values["A", "other_adjustment", 15] == values["B", "adjusted", 15] == [0.125] * 14
    assert values["A", "population", 0] == values["B", "population", 0]
