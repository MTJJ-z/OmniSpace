from types import SimpleNamespace

import numpy as np
import pytest

from homelearn.reports.contrasts import contrast
from homelearn.reports.service import equal_windows, manual_balance
from homelearn.studies.challenge import by_mode, corrupt


def test_noisy_columns_are_nested_and_mixed_and_known_mode_share_test_dates():
    y = np.ones(40)
    tick = np.arange(40) * 144 + 101
    data = SimpleNamespace(
        data={"mode": np.arange(40) % 2, "setpoint": 25 * y, "tick": tick, "start_ready": tick + 7}
    )
    specific, mixed = [w for _, w in by_mode(data, 1, 5, 3)]
    np.testing.assert_equal(specific.future, mixed.future)
    assert specific.train[-1] == mixed.train[-1] < specific.future[0]
    assert not np.array_equal(specific.train, mixed.train)
    x = np.arange(160, dtype=float).reshape(40, 4)
    arms = dict(corrupt(x, {"nuisance": [5, 10], "missing": [0.1, 0.3]}, 15))
    np.testing.assert_equal(arms["noise_5"], arms["noise_10"][:, :9])
    assert np.all(np.isnan(arms["missing_0.3"])[np.isnan(arms["missing_0.1"])])
    np.testing.assert_equal(x, arms["clean"])


def test_matched_windows_exclude_unexecuted_offers_and_ignore_automatic_truth():
    trace = {"days": []}
    for i in range(4):
        approved = i == 1
        trace["days"].append(
            {
                "day": i,
                "trial": 1 if i <= 1 else None,
                "version": None if i <= 1 else 1,
                "candidate": "cool" if i <= 1 else "off",
                "candidate_target": 24,
                "action": "off" if i <= 1 else "cool",
                "target": 24,
                "next_version": 1 if i >= 1 else None,
                "reply": "accept" if approved else None,
                "precision": 1.0,
            }
        )
    truth = [{"mode": "cool", "target": 24}] * 3 + [{"mode": "off", "target": None}]
    pair = equal_windows(trace, truth, 2)[0]
    assert pair["before"] == 1 and pair["after"] == 0.5
    assert equal_windows(trace, truth, 3) == []
    trace["interventions"] = [{"mode": [1, 1, 1], "target": [24, 24, 26]}]
    assert manual_balance(trace, {"actions": 3, "unwanted": 1}) == 0


def test_unmatched_rows_rejected():
    with pytest.raises(ValueError):
        contrast({"a": 1}, {"b": 2}, "loss", 1)
