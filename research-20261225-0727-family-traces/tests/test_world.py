import numpy as np
import pytest

from familytrace.building import (
    ACTOR,
    BED_W,
    DOORS,
    FRIDGE_C,
    FRIDGE_W,
    MODE,
    PM,
    TANK_W,
    TEMP,
    VAPOUR,
    mix,
    saturation,
    solve,
)
from familytrace.cohort import cases
from familytrace.layout import (
    BATH,
    BED,
    DAY,
    ENTRY,
    FETCH,
    GAME,
    OUT,
    SHOWER,
    SLEEP,
    TV,
    edges,
    rises,
)
from familytrace.life import check_life, lives


def test_disjoint_inputs():
    panels = list(cases(g) for g in ("development", "paired", "replication"))
    rows = sum(panels, ())
    assert len(rows) == 12 + 231 + 128
    assert len({r.key for r in rows}) == len({r.seed for r in rows}) == len(rows)
    with pytest.raises(ValueError):
        cases("test")


def test_life_continues():
    crossing = 0
    waited = 0
    count = 0
    for c in cases("development"):
        w = lives(c)
        check_life(w)
        assert np.all((w.task == SHOWER).sum(axis=0) <= 1)
        assert np.all((w.zone == BATH).sum(axis=0) <= 1)
        t = np.arange(DAY, w.n, DAY)
        crossing += int((np.isin(w.task[:, t], [TV, GAME]) & (w.task[:, t] == w.task[:, t - 1])).sum())
        waited += int((w.flags["wait"] > 0).sum())
        count += (w.task == FETCH).any()
        for i in range(w.members):
            assert (w.task[i] == SLEEP).any()
        assert np.all(np.isin(w.zone[w.task == FETCH], [ENTRY]))
        assert np.all((w.zone == OUT) == (w.task == 0))
    assert crossing > 0 and waited > 0 and count > 0


def test_moves_repeat_exactly(building):
    a = building.loads.life
    b = lives(a.case)
    assert np.array_equal(a.zone, b.zone)
    assert np.array_equal(a.task, b.task)
    assert (a.assigned == b.assigned).all()


def test_meals_and_interruption(building):
    a = building.loads
    pick = np.flatnonzero(a.life.flags["pickup"])
    assert len(pick)
    assert a["entry.contact.open"][pick].all()
    assert not np.array_equal(a["entry.contact.open"], ~a["entry.lock.locked"])
    for t in pick:
        assert a["entry.bell.ring"][max(0, t - 5) : t + 1].any()
    watts = a["kitchen.hob.watts"]
    assert np.all(watts[a.life.flags["simmer"]] < 500)
    assert np.any(watts >= 1500)


def test_storage_and_water(building):
    d = building.loads
    washer = d["balcony.washer.watts"]
    a, b = edges(washer > 0)
    assert len(a) > 1 and np.max(washer) > 1400
    assert any(np.ptp(washer[s:e]) > 1000 for s, e in zip(a, b, strict=True))
    assert (d["balcony.washer.flow"][washer == 0] == 0).all()
    assert ((d["balcony.washer.flow"] == 0) & (washer > 0)).any()
    assert np.allclose(
        sum(v for k, v in d.signals.items() if k.endswith(".flow") and not k.startswith("home.")),
        d["home.water.flow"],
    )
    assert ((d["bath.shower.flow"] == 0) & (building.op(TANK_W) > 0)).any()
    assert building.op(FRIDGE_C)[building.op(FRIDGE_W) > 0].min() >= 3.2


def test_sleep_is_not_an_actor(building):
    life = building.loads.life
    mask = building.op(ACTOR) > 0
    starts = np.flatnonzero(mask)
    actor = building.op(ACTOR)[mask].astype(int) - 1
    assert len(actor) > 0
    assert np.all(life.zone[actor, starts] == BED)
    assert not np.any(life.task[actor, starts] == SLEEP)
    assert np.array_equal(starts, rises(building.op(MODE) > 0))
    assert np.all((building.op(MODE) > 0) == (building.op(BED_W) > 0))


def test_rooms_exchange_without_creating_mass():
    rng = np.random.default_rng(2500)
    state = rng.uniform(0.0, 40.0, (8, 6))
    delta = np.zeros_like(state)
    mix(DOORS, state, rng.uniform(size=len(DOORS)), rng.uniform(size=len(DOORS)), delta)
    np.testing.assert_allclose(delta.sum(axis=0), 0, atol=1e-10)
    assert np.linalg.norm(delta[:, PM]) > 0
    assert 17.1 < saturation(20.0) < 17.5


def test_coupling_changes_neighbour(building):
    b = solve(building.loads, exchange=0.0)
    assert np.max(np.abs(b.climate[:, BED, TEMP] - building.climate[:, BED, TEMP])) > 0.05
    assert np.max(np.abs(b.climate[:, BED, VAPOUR] - building.climate[:, BED, VAPOUR])) > 0.05
    assert np.all(b.climate[:, :, PM] >= 0)
