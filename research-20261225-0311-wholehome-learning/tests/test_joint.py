import numpy as np
import pytest

from homelearn.reports.joint import Block, evaluate, predict


def test_with_no_manual_starts_no_model_can_suggest_a_temperature():
    x = np.arange(15, dtype=float).reshape(-1, 1)
    panel = Block(x, np.zeros(15), np.full(15, np.nan), np.full(15, np.nan))
    preds = list(predict(panel, x[:3], {k: [0.0] * 3 for k in ("mean", "tabpfn", "forest")}))
    assert len(preds) == 4 and all(r["target"] is None for r in preds)
    for r in preds:
        assert evaluate(r, {"start": [1, 0, 1]}, 0.5)["actions"] == 0
    with pytest.raises(ValueError, match="conditional"):
        Block(x, np.zeros(15), np.zeros(15), np.full(15, np.nan))


def test_joint_prediction_validates_whole_command():
    raw = {"p": [0.9, 0.9, 0.8, 0.7, 0.6], "mode": [0, 0, 0, 1, 1], "target": [25, 26, 26, 21, 21]}
    actual = {"start": [1, 0, 1, 1, 1], "mode": [0, None, 0, 0, 1], "setpoint": [26, None, 23, 26, 21]}
    a = evaluate(raw, actual, 0.5)
    assert a == {
        "hits": 2,
        "wrong_mode": 1,
        "wrong_temperature": 1,
        "unwanted": 1,
        "actions": 5,
        "opportunities": 5,
        "demand": 4,
    }
    b = evaluate(raw, actual, 0.8)
    assert b["actions"] == 3 and b["hits"] == 1 and b["unwanted"] == 1
    with pytest.raises(ValueError, match="invalid"):
        evaluate(dict(raw, p=[0.9] * 4), actual, 0.5)
