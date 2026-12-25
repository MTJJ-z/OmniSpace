import numpy as np
import pyarrow as pa

from homelearn.channels import Channel
from homelearn.contracts import AC, DAY
from homelearn.features.catalog import VOCABULARY, calculate
from homelearn.generate import generation_id, one
from homelearn.labels import observed, triggers
from homelearn.observations import Timeline
from homelearn.prepare import build
from homelearn.runtime import Cohort
from homelearn.storage import Public


def tiny():
    t = np.arange(DAY)
    raw = {
        "home.occupancy.bedroom_entry": np.isin(t, [105, 110]),
        "home.occupancy.p1": np.where(t >= 105, 1, 7),
        AC + ".on": np.zeros(DAY),
        "home.gateway.ac_log": np.ones(DAY),
        "bedroom.air.temp": np.full(DAY, 27.0),
        "bedroom.thermometer.temp": np.full(DAY, 27.0),
    }
    return Timeline({name: Channel("n") for name in raw}, pa.table({"tick": t, "received": t, **raw}))


def activity(who="person"):
    return pa.Table.from_pylist(
        [
            dict(
                object=AC,
                tick=at,
                received=at,
                attribute=a,
                value=v,
                source=who,
                member="P1" if who == "person" else None,
            )
            for at, a, v in [(106, "mode", "cool"), (106, "target", "24"), (113, "mode", "off")]
        ]
    )


def test_two_clocks_no_backfill():
    data = tiny()
    data.received = data.received.copy()
    data.received[104:106] = [110, 108]
    data.values["bedroom.air.temp"] = np.arange(DAY, dtype=float)
    rows = data.snapshot([105, 106, 107, 108])
    v, age = rows.latest("bedroom.air.temp", with_age=True)
    np.testing.assert_array_equal(v, [103, 106, 107, 108])
    np.testing.assert_array_equal(age, [2, 0, 0, 0])
    assert np.isnan(rows.latest("bedroom.air.temp", 1)[0])
    assert np.isnan(data.snapshot([0]).history("bedroom.air.temp", 8)[0, 1:]).all()
    # Arrival of the old packet at 108 must not replace newer observations.
    assert rows.history("bedroom.air.temp", 6)[-1, 3] == 105


def test_lost_first_entry_cannot_make_a_second_entry_eligible():
    data = tiny()
    data.received = data.received.copy()
    data.received[105] = 107
    assert triggers(data).reason[0] == "prior_uncertain"
    data.values["home.occupancy.p1"] = np.where(np.arange(DAY) >= 110, 1.0, 7.0)
    data.values["home.occupancy.p1"][105] = np.nan
    data.values["home.occupancy.bedroom_entry"] = np.where(np.arange(DAY) == 110, 1.0, 0.0)
    data.values["home.occupancy.bedroom_entry"][105] = np.nan
    assert triggers(data).reason[0] == "prior_uncertain"


def test_exactly_one_trigger_per_day_and_no_self_confirmation():
    data = tiny()
    op = triggers(data)
    assert op.ticks.tolist() == [105]
    off = observed(data, pa.table({}), op)
    assert off["start"][0] == 0
    assert np.isnan(off["setpoint"][0])
    bot = observed(data, activity("policy"), op)
    assert np.isnan(bot["start"][0])
    assert bot["label_status"][0] == "intervened"
    user = observed(data, activity(), op)
    assert user["start"][0] == 1
    assert user["setpoint"][0] == 24 and user["mode"][0] == 0
    assert user["duration"][0] == 70
    assert user["reach_state"][0] == "not_reached" and np.isnan(user["reach"][0])
    data.values["home.gateway.ac_log"] = np.ones(DAY)
    data.values["home.gateway.ac_log"][106] = 0
    assert np.isnan(observed(data, pa.table({}), op)["start"][0])


def test_missing_is_not_a_negative_or_a_duration():
    d = tiny()
    op = triggers(d)
    d.values["bedroom.air.temp"] = np.full(DAY, 27.0)
    d.values["bedroom.air.temp"][108] = 25
    assert observed(d, activity(), op)["reach"][0] == 20
    d.values["bedroom.air.temp"][107] = np.nan
    assert observed(d, activity(), op)["reach_state"][0] == "sensor_gap"
    truncated = observed(d, activity().slice(0, 2), op)
    assert truncated["label_status"][0] == "start"
    assert np.isnan(truncated["duration"][0])
    assert truncated["reach_state"][0] == "right_censored"
    d.values["bedroom.thermometer.temp"] = np.full(DAY, 31.0)
    assert triggers(d).reason[0] == "conflict"


def test_future_changes_leave_features_invariant(tmp_path, monkeypatch):
    monkeypatch.setattr("homelearn.runtime.RUNS", tmp_path)
    co = Cohort("verify", 1, 35, 281)
    one((co, 0, generation_id(co)))
    public = Public.for_home(co, 0)
    table = build(public)
    assert not (
        {"wish", "trait", "correct", "preferred", "consent", "activation"} & set(table.column_names)
    )
    timeline = Timeline.load(public)
    target = triggers(timeline)
    tick = target.ticks[target.eligible][3]
    inputs = calculate(timeline.snapshot([tick]))
    for field in timeline.schema:
        data = timeline.unpack(field).copy()
        data[tick + 1 :] = 1e8
        timeline.values[field] = data
    altered = calculate(timeline.snapshot([tick]))
    assert set(inputs) == set(VOCABULARY)
    for field in inputs:
        np.testing.assert_equal(inputs[field], altered[field])
