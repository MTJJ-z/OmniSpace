import numpy as np

from familytrace.cohort import cases
from familytrace.interventions import experiment


def test_same_room_and_neighbor_response():
    row, curves = experiment(cases("development")[0])
    assert all(len(line) == 151 and line[0] == 0 for line in curves.values())
    assert row["penalty_kwh"] > 0 and row["cooling_loss"] > 0
    assert 0 < row["next_room_cooling"] < row["closed_cooling"]
    assert row["pm_delay"] > 0 and row["vapour_after_end"] > 0
    assert 0 < row["hood_reduction"] < 100 and 0 < row["exhaust_reduction"] < 100
    assert not any(row[k] for k in ("no_link_heat", "isolated_pm", "isolated_vapour"))
    assert np.all(curves["disconnected"] == 0)
    for source, other in [
        ("kitchen_pm", "living_pm"),
        ("bath_vapour", "bed_vapour"),
        ("bed_closed", "neighbour"),
    ]:
        assert curves[source][1] > 0
        assert curves[other][1] == 0 and curves[other][2] > 0
