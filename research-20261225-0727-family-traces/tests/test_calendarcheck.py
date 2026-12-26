import numpy as np
import pytest

from familytrace.calendarcheck import CONTROLS, counts, daily, permute, strata, verify
from familytrace.observer import DAY_S, sequences
from familytrace.receiptcheck import SPAN


def test_shuffle_whole_evenings_across_matching_slots():
    mode = np.arange(365) % 3
    rows = np.arange(len(mode))
    for control in CONTROLS:
        groups = strata(mode, control)
        order = permute(groups, 20, np.random.default_rng(123))
        assert (np.sort(order) == rows).all() and (order != rows).any()
        assert (order % 7 == rows % 7).all()
        if control != "annual_weekday":
            assert (order // 28 == rows // 28).all()
        if control == "fixed_dates":
            assert (mode[order] == mode).all()
        assert len(np.unique(order, axis=0)) > 1


def test_windows_agree_with_observer_after_reordering():
    rng = np.random.default_rng(4321)
    arr = np.array([[1, 18 * 3600, 25]] * 120, dtype=int)
    arr[:, 1] += rng.integers(0, 6, len(arr)) * 1200
    arr[:, 2] += rng.integers(0, 2, len(arr))
    arr[2::19] = 0
    arr[4::23] = (2, 71000, 24)
    arr[7::37] = (1, 70000, 27)
    order = permute(strata(arr[:, 0], "local_weekday"), 12, rng)
    panels = arr[order]
    for matrix, output in zip(panels, counts(panels), strict=True):
        records = [
            dict(day=i, t=i * DAY_S + t, mode=m, value=v) for i, (m, t, v) in enumerate(matrix) if m
        ]
        np.testing.assert_array_equal(daily(records, len(matrix)), matrix)
        for days, row in zip(SPAN, output, strict=True):
            exact = list(sequences(records, days))
            assert row[1] == len(exact) and row[2] == bool(exact)


def test_exact_limits_missing_evening_and_empty_tail():
    row = np.array([(1, 60300, 26)] * 8)
    row[0] = (1, 65700, 27)
    row[-1] = 0
    assert counts(row[None])[0, -1].tolist() == [1, 1, 1, 1, 0, 1]
    reference = {k: np.zeros((1, len(row) + 1 - k), bool) for k in SPAN}
    assert counts(row[None], reference)[0, -1].tolist() == [1, 1, 1, 0, 1, 0]
    reference[7][0, 1] = True
    assert counts(row[None], reference)[0, -1].tolist() == [1, 1, 1, 1, 0, 0]
    row[0, 1] += 1
    assert counts(row[None])[0, -1].tolist() == [1, 0, 0, 0, 0, 0]
    row[3] = 0
    assert counts(row[None])[0, -1].tolist() == [0, 0, 0, 0, 0, 0]
    event = dict(t=65700, day=0, mode=1, value=25)
    with pytest.raises(ValueError, match="evening"):
        daily([event, event], 10)


def test_temporal_tables_match_observed_evenings():
    verify()
