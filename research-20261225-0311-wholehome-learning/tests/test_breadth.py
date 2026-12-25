import numpy as np
import pyarrow as pa
import pytest

from homelearn.channels import Channel
from homelearn.contracts import DAY
from homelearn.features.catalog import CORE
from homelearn.observations import Timeline
from homelearn.reports.breadth import all_observed
from homelearn.studies.windows import History


def test_whole_house_ablation_uses_same_features_and_rejects_delayed_messages():
    times = np.arange(DAY)
    arrivals = times.copy()
    arrivals[1] = 3
    sensor = "living.tv.on"
    frame = {
        "bedroom.air.temp": [245] * DAY,
        "outside.station.temp": [302] * DAY,
        "bedroom.air.rh": [520] * DAY,
        "bedroom.ac.on": [0] * DAY,
        sensor: [1, 0, None, *([0] * (DAY - 3))],
    }
    timeline = Timeline(
        {k: Channel("value", 1 if k.endswith(".on") else 10) for k in frame},
        pa.table({"tick": times, "received": arrivals, **frame}),
    )
    values = [24.5, 30.2, 52.0, 18.0, 0.5]
    panel = History(
        pa.table({"day": [0], "tick": [2], **{k: [v] for k, v in zip(CORE, values, strict=True)}})
    )
    matrix = all_observed(timeline, panel, np.array([0]))
    assert matrix.shape == (1, 7)
    assert matrix[0].tolist() == [*values, 0, 1]
    timeline.values["bedroom.ac.on"][2] = 1
    with pytest.raises(ValueError, match="off-to-on"):
        all_observed(timeline, panel, np.array([0]))
