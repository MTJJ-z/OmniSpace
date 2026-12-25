import numpy as np

from familytrace.chains import CONTACT, STOVE
from familytrace.cohort import cases
from familytrace.devices import appliances
from familytrace.dining import prepare, reserve, serve
from familytrace.experiment import jobs, validate_isolation
from familytrace.layout import BED, EAT, KITCHEN, SHOWER, SLEEP
from familytrace.life import lives
from familytrace.variation import choices, integrate, stove, weekly


def test_contiguous_reservation():
    free = np.array([0, 1, 1, 1, 0, 1, 1, 1, 1, 0], bool)
    assert reserve(free, 0, 10, 5, 5) is None
    assert reserve(free, 0, 10, 3, 3) == 1
    assert reserve(free, 1, 9, 7, 3) == 6
    assert reserve(free, 2, 6, 2, 3) is None


def test_reheating_and_eating_do_not_redraw_the_day(building):
    base = building.loads
    prior = base.life
    index = np.flatnonzero(prior.flags["pickup"])
    p, items = serve(prior)
    d = prepare(base, p, items)
    assert items == serve(prior)[1]
    validate_isolation(base, d, items)
    assert np.array_equal(index, np.flatnonzero(prior.flags["pickup"]))
    assert np.array_equal(d[STOVE], base[STOVE])
    assert np.all(d.active <= d.occupied)
    assert np.all(d.active[:, KITCHEN] <= d.awake[:, KITCHEN])
    assert np.allclose(
        (d["home.water.flow"] - base["home.water.flow"]),
        (d["kitchen.tap.flow"] - base["kitchen.tap.flow"]),
        atol=2e-6,
    )
    extra = sum(i.end - i.table for i in items)
    assert (p.task == EAT).sum() == (prior.task == EAT).sum() + extra
    assert all(d[CONTACT][m.start] for m in items if m.kind == "delivery")
    assert np.array_equal(d["bath.shower.flow"], base["bath.shower.flow"])


def test_sleep_shift_keeps_hosts_and_meal_times():
    groups = set()
    for c in cases("development")[:4]:
        original = lives(c)
        base = appliances(original)
        adjusted, items = serve(original)
        groups.update(i.kind for i in items)
        p = weekly(adjusted)
        for kind in (EAT, SHOWER):
            assert np.array_equal(p.task == kind, adjusted.task == kind)
        assert (p.task[0] == SLEEP).any()
        assert np.all(p.zone[0, p.task[0] == SLEEP] == BED)
        d = prepare(base, p, items)
        q = stove(d)
        validate_isolation(base, q, items)
        assert np.allclose(
            q.heat[:, KITCHEN] - d.heat[:, KITCHEN], (q[STOVE] - d[STOVE]) * 0.48, atol=2e-4
        )
        assert np.shares_memory(q["bath.shower.flow"], base["bath.shower.flow"])
        assert not np.shares_memory(q[STOVE], base[STOVE])
    assert groups == {"delivery", "simple", "saved", "reheat"}


def test_unmodified_intentions_restore_entire_building(building):
    x = building.loads
    y = integrate(x, choices(x.life, 0))
    assert np.array_equal(y.watts, building.watts)
    assert np.array_equal(y.climate, building.climate)
    assert all(np.array_equal(v, y.electricity[k]) for k, v in building.electricity.items())
    assert np.array_equal(choices(x.life), choices(x.life))


def test_plans_do_not_share_seeds():
    assert len(jobs("pilot")) == 32 and len(jobs("check")) == 192
    assert not {c.seed for c in jobs("pilot")} & {c.seed for c in jobs("check")}
