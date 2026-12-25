import numpy as np
import pytest

from familytrace.bathing import SHOWER_METER
from familytrace.cohort import cases as original
from familytrace.exposure import last_state, loss_clock, meter_scores, unplugged
from familytrace.housework import RICE, WASHER, flexible, visit
from familytrace.integrated import cases, worlds
from familytrace.layout import DAY, EAT, KITCHEN, LAUNDRY, OUT, PREP, SHOWER, SLEEP, TV, rises
from familytrace.life import check_life, lives
from familytrace.sensors import DTYPE


def test_no_use_when_no_time_for_visiting():
    src = lives(original("development")[0])
    free = flexible(src)
    free.fill(False)
    start = DAY + 30
    before = src.task.copy()
    rng = np.random.default_rng(1)
    free[0, start : start + 3] = True
    assert visit(src, free, start, start + 1, 3, KITCHEN, PREP, rng) is None
    np.testing.assert_array_equal(src.task, before)


def test_combined_routines_keep_appointments_and_physical_occupants():
    (base, new), plans = worlds(original("development")[0])
    check_life(new.life)
    assert plans and np.any(new[RICE] > 50)
    for task in (EAT, SHOWER, SLEEP):
        assert np.array_equal(base.life.task == task, new.life.task == task)
    assert np.array_equal(base.life.zone == OUT, new.life.zone == OUT)
    assert len(rises(new[RICE] > 50)) == len(plans)
    assert all(new.life.zone[i, a] == KITCHEN and a < b <= t for i, a, b, t in plans)
    assert not ((new[SHOWER_METER] > 0) & (base[SHOWER_METER] == 0)).any()
    assert not ((new[WASHER] > 0) & (base[WASHER] > 0) & (base[WASHER] != new[WASHER])).any()
    begin = rises((new[WASHER] > 0) & (base[WASHER] == 0))
    assert (new.life.task[:, begin] == LAUNDRY).any(axis=0).all()
    assert (new["living.tv.watts"][(new.life.task == TV).any(axis=0)] > 0).all()
    assert len({c.seed for p in ("practice", "audit") for c in cases(p)}) == 172


def test_no_buffered_delivery_across_power_loss():
    ordinary = np.array([0, 1, 1, 0, 1, 0, 0, 0], bool)
    off = np.array([0, 0, 1, 0, 0, 0, 1, 0], bool)
    release, start, stop = loss_clock(ordinary, off)
    assert release.tolist() == [0, 8, 8, 3, 5, 5, 8, 7]
    assert start.tolist() == [1, 4, 6] and stop.tolist() == [3, 5, 7]
    assert not unplugged(np.zeros(20), 12).any()


def test_receipt_ages_expire_and_uncertain_minutes_are_not_starts():
    records = np.array(
        [(61, 0, 75, 0), (106, 0, 65, 625), (123, 0, 128, 33), (361, 0, 330, 0)], dtype=DTYPE
    )
    hot, keep, age = last_state(records, 8)
    assert hot.tolist() == [False, True, False, False, False, False, False, False]
    assert keep.tolist() == [False, False, True, True, True, True, False, False]
    assert age[0] > 8 and age[1:].tolist() == [0, 0, 1, 2, 3, 0, 1]
    answer = meter_scores(np.array([0, 600, 32, 0, 0, 0, 0, 0]), records, np.zeros(8, bool), 2)
    assert answer["matched"] == 1 and answer["still_on"] == 3 and answer["still_on_recent"] == 1
    assert answer["unknown"] == 3
    with pytest.raises(ValueError):
        last_state(records[::-1], 8)
