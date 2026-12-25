import numpy as np
import pytest

from familytrace.fieldcheck import OCTOBER, SIZE, daily, poststratify, windows
from familytrace.layout import DAY


def test_cross_midnight_start_is_not_counted_twice():
    x = np.zeros(3 * DAY, bool)
    x[DAY - 3 : DAY + 5] = True
    x[DAY + 60 : DAY + 65] = True
    starts, duration = daily(x)
    assert starts.tolist() == [1, 1, 0]
    assert duration.tolist() == [3, 10, 0]


def test_same_resident_available_every_evening_and_no_annual_wrap():
    present = np.ones((2, 365), bool)
    calendar = np.arange(365)
    assert OCTOBER == 291
    parts = list(windows(calendar, present))
    assert ("oct19", 291) in parts and ("oct19_present", 291) in parts
    assert [offset for panel, offset in parts if panel == "year"] == list(range(1, 365, 7))
    present[0, 291] = present[1, 292] = False
    assert present.any(axis=0).all()
    assert ("oct19_present", 291) not in windows(calendar, present)
    assert set(panel for panel, _ in windows(np.roll(calendar, 70), present)) == {"year"}
    calendar[11] = calendar[12]
    with pytest.raises(ValueError):
        list(windows(calendar, present))


def test_diary_weights_applied_before_filtering_inactive_appliances():
    size = np.array([1, 1, 1, 2, 2, 3])
    w = poststratify(size)
    np.testing.assert_allclose(np.bincount(size, weights=w)[1:], SIZE)
    keep = np.array([True, False, False, True, False, True])
    assert w[keep].sum() == pytest.approx(17 / 3 + 84 / 2 + 114)
    with pytest.raises(ValueError):
        poststratify(size[:-1])
