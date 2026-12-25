from dataclasses import replace

import numpy as np
import pyarrow as pa
import pytest

from homelearn.contracts import DAY, Task
from homelearn.studies.evaluate import fit, scores
from homelearn.studies.windows import Design, History


def history():
    d = np.arange(35)
    tick = d * DAY + 111
    return History(
        pa.table(
            dict(
                day=d,
                tick=tick,
                start_ready=tick + 7,
                start=np.where(d % 4 == 0, np.nan, d % 2),
                indoor=np.arange(35) + 0.5,
            )
        )
    )


def test_effective_count_and_pairing():
    data = history()
    design = Design("toy", 1, ["start"], [1, 15], 5, ["mean", "linear"], ["minimal"])
    a, b = data.windows(design)
    assert a.train.tolist() == [1]
    assert b.train[-1] == 19 and len(b.train) == 15
    assert b.future.tolist() == [21, 22, 23, 25, 26]
    recent, normal = data.windows(replace(design, anchor=15))
    np.testing.assert_equal(recent.future, normal.future)
    assert recent.train[0] == normal.train[-1]
    matrix = data.matrix(["indoor"])
    p, q = (fit(data, b, m, "minimal", matrix) for m in design.predictors)
    assert p["test_days"] == q["test_days"] and p["actual"] == q["actual"]
    with pytest.raises(ValueError, match="approved"):
        data.matrix(["start"])
    data.data["start_ready"] = data.data["start_ready"].copy()
    data.data["start_ready"][1] = 12200000
    with pytest.raises(ValueError, match="unsettled"):
        list(data.windows(design))


def test_known_scores():
    a = scores(Task.START, np.array([1, 0]), np.array([0.2, 0.4]))
    assert a["loss"] == pytest.approx(0.4)
    assert a["accuracy"] == 0.5
    b = scores(Task.TEMP, np.array([27, 26]), np.array([27, 24]))
    assert b["loss"] == 1
    assert b["accuracy"] == 0.5
