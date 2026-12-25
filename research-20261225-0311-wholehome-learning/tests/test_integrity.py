from dataclasses import asdict, replace

import pytest

from homelearn.replication.run import protocol
from homelearn.reports.integrity import check_forecast, verify_protocol
from homelearn.reports.startup import variants
from homelearn.storage import settings


def test_precommitted_protocols_match_checkout_before_long_runs():
    groups = [settings("blind"), *protocol()[0]]
    assert len(set(verify_protocol(c) for c in groups)) == 3
    with pytest.raises(ValueError, match="configuration"):
        verify_protocol(replace(groups[0], seed=groups[0].seed + 1))


def test_independent_rescore_detects_tampering_and_delayed_labels():
    row = {
        "task": "start",
        "train_days": [0, 1],
        "test_days": list(range(2, 16)),
        "n": 2,
        "prediction": [0.8] * 14,
        "actual": [1] * 14,
        "loss": 0.04,
        "accuracy": 1.0,
    }
    data = {
        "tick": list(range(0, 160, 10)),
        "start_ready": list(range(3, 163, 10)),
        "start": [0] + [1] * 15,
    }
    assert check_forecast(row, data) == pytest.approx(0.04)
    with pytest.raises(ValueError, match="loss"):
        check_forecast(dict(row, loss=0.1), data)
    with pytest.raises(ValueError, match="chronological"):
        check_forecast(dict(row, train_days=[1, 2]), data)
    with pytest.raises(ValueError, match="bounds"):
        check_forecast(dict(row, prediction=[float("nan")] * 14), data)
    data["start_ready"][1] = 20
    with pytest.raises(ValueError, match="leaks"):
        check_forecast(row, data)


def test_sensitivity_controls_keep_all_unrelated_settings_equal():
    control, *others = variants()
    for p in others:
        assert (p.algorithm, p.book, p.limit) == (control.algorithm, control.book, control.limit)
        changed = {k for k, v in asdict(control.gate).items() if getattr(p.gate, k) != v}
        assert len(changed) == 1 or changed == {"min_days", "min_specific_days"}
        assert p.gate.min_specific_days == p.gate.min_days >= 15
