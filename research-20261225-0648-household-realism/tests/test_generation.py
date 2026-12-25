from dataclasses import replace

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from homelearn.contracts import AC, DAY, Mode, Origin
from homelearn.ingest import acquire

from realism.activities import ROOMS
from realism.bridge import path_at
from realism.climate import month
from realism.datasets import PILOT, TEST, YEAR, evaluation, fingerprints
from realism.sampling import POST, PRE, decisions, disconnect, disconnect_mask, ideal, validate
from realism.world import VARIANTS, generate


def test_partitions():
    seeds = [{c.seed_at(i) for i in range(c.homes)} for c in (YEAR, PILOT, TEST)]
    assert len(set.union(*seeds)) == sum(map(len, seeds))
    assert len(list(evaluation())) == 231
    assert path_at(0).name == "H7001.parquet" and path_at(TEST.homes - 1).name == "H7512.parquet"
    assert not set(PRE) & set(POST)
    assert fingerprints()["generator"]


def test_calendar():
    assert list(month([0, 30, 31, 58, 59, 334, 364])) == [1, 1, 2, 2, 3, 12, 12]


@pytest.mark.parametrize("variant", VARIANTS)
def test_physical_invariants(variant):
    world = generate(replace(PILOT, days=85), 3, variant)
    s = world.signals
    assert len(s.spec) >= 230
    assert np.array_equal(sum(s[k + ".presence.count"] for k in ROOMS[1:]), s["home.occupancy.people"])
    assert np.all(s["home.occupancy.p1"][s["home.occupancy.sleep"]] == 1)
    assert np.array_equal(s[AC + ".on"], s[AC + ".watts"] > 0)
    assert np.array_equal(s[AC + ".on"], s[AC + ".target"] > 0)
    assert np.isfinite(s["bedroom.air.temp"]).all()
    assert np.all(np.diff(s["home.meter.import"]) >= 0)
    assert all(e.source == Origin.PERSON for e in world.commands)
    starts = [e for e in world.commands if e.attribute == "mode" and e.value != Mode.OFF]
    assert [e.tick for e in starts] == list(
        np.flatnonzero(np.diff(s[AC + ".on"].astype(int), prepend=0) > 0)
    )
    clean = ideal(world).to_pandas()
    for _, row in clean[clean.start == 1].iterrows():
        matches = [e for e in starts if row.tick < e.tick <= row.tick + 3]
        assert len(matches) == 1 and matches[0].member == "P1"
        assert row["mode"] == (matches[0].value == Mode.HEAT)
        assert row.setpoint == s[AC + ".target"][matches[0].tick]


@pytest.fixture(scope="module")
def packets():
    w = generate(PILOT, 3)
    return acquire(w.signals, w.commands, PILOT.seed_at(3))


def test_once_per_day_and_separation(packets):
    seed = PILOT.seed_at(3)
    failed = disconnect_mask(len(packets.samples), seed)
    t = decisions(disconnect(packets, failed))
    assert len(t) == PILOT.days and t.num_columns == 76
    assert set(t.column_names) == set(PRE + POST)
    assert not {"shift", "habit_offset", "strain", "consent", "adoption"} & set(t.column_names)
    assert np.any(t["start"].to_numpy() == 0)
    assert np.any(np.isnan(t["start"].to_numpy()))
    assert t.equals(decisions(disconnect(packets, disconnect_mask(len(packets.samples), seed))))
    bad = t.set_column(
        t.schema.get_field_index("start_ready"), "start_ready", pa.array(np.zeros(len(t)))
    )
    with pytest.raises(ValueError):
        validate(bad)


@pytest.mark.parametrize("outcome", [0, 1])
def test_post_decision_outage_cannot_relabel_or_change_features(packets, outcome):
    table = decisions(packets)
    day = np.flatnonzero(table["start"].to_numpy() == outcome)[0]
    tick = table["tick"][int(day)].as_py()
    failed = np.arange(len(packets.samples)) == tick + 1
    disrupted = decisions(disconnect(packets, failed))
    assert disrupted.select(PRE).slice(day, 1).equals(table.select(PRE).slice(day, 1))
    assert disrupted["label_status"][int(day)].as_py() == "lost_log"
    assert disrupted["start"][int(day)].as_py() is None
    assert disrupted["start_ready"][int(day)].as_py() == -1


def test_late_entry_does_not_become_another_live_opportunity(packets):
    table = decisions(packets)
    day = int(np.flatnonzero(table["start"].to_numpy() == 1)[0])
    tick = table["tick"][day].as_py()
    times = packets.samples["received"].to_numpy().copy()
    times[tick] += 1
    altered = packets.samples.set_column(1, "received", pa.array(times))
    assert decisions(replace(packets, samples=altered))["start"][day].as_py() is None


def test_original_parquet_equivalence():
    w = generate(YEAR, 0, "original")
    actual = decisions(acquire(w.signals, w.commands, YEAR.seed_at(0)))
    path = YEAR.path / "examples/H0001.parquet"
    if path.exists():
        assert actual.equals(pq.read_table(path))
    assert len(actual) == 365 and np.all(actual["tick"].to_numpy() < 365 * DAY)
