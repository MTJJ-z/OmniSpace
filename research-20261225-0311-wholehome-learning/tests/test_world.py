import numpy as np
import pytest

from homelearn.contracts import AC, DAY, OFF, Action, Mode, Origin
from homelearn.freeze import check_seal, seal
from homelearn.generate import generation_id, one
from homelearn.ingest import acquire
from homelearn.runtime import Cohort
from homelearn.storage import Public
from homelearn.world.house import CONNECTIONS
from homelearn.world.plant import operate
from homelearn.world.simulate import simulate


@pytest.fixture
def cohort():
    return Cohort("sandbox", 2, 95, 39332)


@pytest.mark.parametrize("alternate", [True, False])
def test_world_conservation_and_available_anchors(cohort, alternate):
    from dataclasses import replace

    traj = simulate(replace(cohort, generator="alternate" if alternate else "standard"), 1)
    s = traj.signals
    assert s.n == cohort.days * DAY
    assert len(s.values) > 230
    assert all(x.rsplit(".", 1)[0] in traj.profile.home.devices for x in s.spec)
    assert all(np.isfinite(x).all() for x in s.values.values())
    np.testing.assert_array_equal(
        sum(s[r + ".presence.count"] for r in CONNECTIONS), s["home.occupancy.people"]
    )
    assert (np.diff(s["home.meter.import"]) >= 0).all()
    assert (np.diff(s["home.water.total"]) >= 0).all()
    assert np.all(s["bath.exhaust.on"][s["bath.shower.on"]])
    assert np.all(s["kitchen.hood.on"][s["kitchen.hob.on"]])
    assert not s[AC + ".on"][s["home.calendar.trip"]].any()
    assert sum(e.wish.on for e in traj.evenings) > 0
    for e, free, r in zip(traj.evenings, traj.free, traj.actual, strict=True):
        assert bool(s["home.occupancy.bedroom_entry"][e.tick]) == e.present
        assert not s[AC + ".on"][e.tick]
        assert (s[AC + ".watts"][e.tick + 1 : e.tick + 1 + len(free)] == r.power).all()
        assert r == operate(e, free, OFF)
        assert all(ev.source == Origin.PERSON and ev.tick > e.tick for ev in r.events)
        if e.wish.on:
            assert e.present
            assert r.events[-1].value == "off"
            assert r.kwh > 0
            auto = operate(e, free, e.wish)
            assert auto.events[0].source == Origin.CONTROL
            assert auto.power == r.power
            assert auto.events[0].member is None
            assert auto.temperature == r.temperature
            if e.wish.mode == Mode.COOL:
                assert r.temperature[1] < free[1]
            else:
                assert r.temperature[1] > free[1]
        elif not e.present:
            with pytest.raises(ValueError):
                operate(e, free, Action(Mode.COOL, 25))


def test_delays_and_independent_missingness(cohort):
    t = simulate(cohort, 0)
    commands = [ev for r in t.actual for ev in r.events]
    a = acquire(t.signals, commands, 20)
    b = acquire(t.signals, commands, 20)
    assert a.samples.equals(b.samples) and a.actions.equals(b.actions)
    assert a.quality["lost"] > 0 and a.quality["delayed_ticks"] > 0
    assert a.samples["outside.station.temp"].null_count >= a.samples.num_rows // 2
    assert (a.actions["received"].to_numpy() >= a.actions["tick"].to_numpy()).all()
    assert not set(a.samples.column_names).intersection(
        {"wish", "preferred", "burden", "trait", "consent"}
    )
    assert "policy" not in a.actions["source"].unique().to_pylist()


def test_partition_integrity_repairs_corruption(tmp_path, monkeypatch, cohort):
    monkeypatch.setattr("homelearn.runtime.RUNS", tmp_path)
    job = cohort, 0, generation_id(cohort)
    rec, skip = one(job)
    assert not skip
    assert one(job) == (rec, True)
    public = Public.for_home(cohort, 0)
    assert set(public.describe()) == {"home", "adjacency", "channels", "step_minutes"}
    assert public.activity(AC).num_rows > 0
    table = public.samples()
    (public.path / "signals.parquet").write_bytes(b"broken")
    assert one(job) == (rec, False)
    assert table.equals(public.samples())


def test_freeze_rejects_protocol_change(tmp_path, monkeypatch):
    monkeypatch.setattr("homelearn.runtime.RUNS", tmp_path)
    blind = Cohort("hold", 1, 1, 24, "alternate", "blind")
    with pytest.raises(RuntimeError, match="freeze"):
        check_seal(blind)
    expected = seal(blind, ["world"], ["configs/blind.json"])
    assert check_seal(blind) == expected
    with pytest.raises(RuntimeError):
        seal(blind, ["world", "ingest.py"], ["configs/blind.json"])
