import csv

import numpy as np
import pyarrow as pa
import pytest

from homelearn.channels import Channel
from homelearn.contracts import DAY
from homelearn.observations import Timeline
from homelearn.reports.example import as_of, evidence, packets, stamp, write_table


def test_public_export_preserves_delays_and_units(tmp_path):
    key = "living.air.temp"
    times = np.arange(DAY)
    arrival = times.copy()
    arrival[1] = 3
    data = Timeline(
        {key: Channel("°C", 10, 1)},
        pa.table({"tick": times, "received": arrival, key: [245, 251, *([None] * (DAY - 2))]}),
    )
    file = tmp_path / "readings.csv"
    assert write_table(file, packets(data, [1])) == DAY
    with file.open(encoding="utf-8-sig", newline="") as lines:
        readings = list(csv.DictReader(lines))
    assert readings[1] == {"sample_time": stamp(1), "available_time": stamp(3), key: "25.1"}
    assert readings[2][key] == ""
    (row,) = as_of(data, {"days": [{"tick": 2}]}, [1])
    assert row["last_value"] == 24.5 and row["age_minutes"] == 20
    assert row["sensor_time"] == row["received_at"] == stamp(0)
    assert stamp(DAY) == "D002 00:00" and stamp(-1) == ""


def test_review_history_excludes_other_trials_and_future_events():
    rule = {"mode": "cool", "target": 25}
    event = {
        "day": 6,
        "source": "manual",
        "weight": 1,
        "supports": True,
        "proposed": rule,
        "observed": rule,
    }
    trace = {
        "journal": [
            {"kind": "evidence", "day": 6, "trial": 2, "item": event},
            {"kind": "evidence", "day": 9, "trial": 3, "item": dict(event, day=9)},
            {"kind": "offer", "day": 8, "trial": 2},
        ]
    }
    (row,) = evidence(trace, [9])
    assert row["review_day"] == 9 and row["source_day"] == 7
    assert not list(evidence(trace, [8]))
    event["day"] = 9
    with pytest.raises(ValueError, match="future"):
        list(evidence(trace, [9]))
