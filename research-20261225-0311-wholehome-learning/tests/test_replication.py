import numpy as np
import pytest

from homelearn.replication.local import indoor5, mode_median, routed
from homelearn.replication.report import summarize
from homelearn.replication.run import protocol


def test_temperature_lookups_use_past_labels_only_and_ties_favor_recent():
    assert indoor5([20] * 6, [1, 0, 0, 1, 1, 0], [21], binary=True) == pytest.approx([0.4])
    assert indoor5([20, 21, 21, 22, 24, 25], [24, 23, 24, 25, 26, 27], [23]) == pytest.approx([25])
    with pytest.raises(ValueError):
        indoor5([21] * 5, [0, 2, 3, 4, 0], [18], binary=True)
    with pytest.raises(ValueError):
        indoor5([21] * 4, [0] * 4, [20])


def test_training_modes_may_route_without_seeing_the_future_mode():
    x = [18, 20, 29, 30]
    y = [22, 23, 26, 26]
    mode = [1, 1, 0, 0]
    assert mode_median(x, y, mode, [19, 29]) == pytest.approx([22.5, 26])
    assert mode_median(x, y, [1] * 4, [17, 33]) == pytest.approx([24.5, 24.5])
    assert routed(mode, y, [19, 28]) == pytest.approx([19, 28])
    assert routed([0] * 4, y, [19, 28]) == pytest.approx([24.5, 24.5])
    with pytest.raises(ValueError, match="mode history"):
        routed([0, 1, np.nan], y[:3], [21])


def test_diagnostics_cannot_be_conflated_with_training_strata():
    observations = []
    for home, g, d in [
        ("a", "one_mode", "new_mode"),
        ("b", "one_mode", "same_mode"),
        ("c", "both_modes", ""),
    ]:
        for m in ("tabpfn", "median"):
            observations.append(
                {
                    "task": "setpoint",
                    "model": m,
                    "home": home,
                    "group": g,
                    "diagnosis": d,
                    "loss": float(m == "median"),
                    "hit": 0.6,
                }
            )
    data = summarize(observations)
    cells = {r["group"]: r for r in data if r["model"] == "tabpfn" and r["control"] == "median"}
    assert cells["all"]["homes"] == 3
    assert cells["one_mode"]["homes"] == 2
    assert cells["new_mode"]["homes"] == 1
    assert cells["both_modes"]["delta"] == -1


def test_replication_is_a_distinct_experiment():
    groups, plan, choices = protocol()
    assert len({c.seed for c in groups}) == len(groups)
    assert all(c.partition == "blind" for c in groups)
    assert plan.sizes == [15] and plan.horizon == 14 and plan.name != "main"
    assert choices["batch_check_homes"] < plan.limit
