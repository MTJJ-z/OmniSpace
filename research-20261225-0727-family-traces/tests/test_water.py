import numpy as np
import pytest

from familytrace.bathing import SHOWER_METER, WATER, Visits, active_minutes, segmentation, water_patterns
from familytrace.layout import SHOWER
from familytrace.waterstudy import homes, receipts


def test_first_packet_and_final_receipt_in_minute():
    above = active_minutes(np.array([75, 128, 146, 292]), np.array([4.0, 4.0, 0.0, 5.0]), 6, 3)
    assert above.tolist() == [False, True, False, False, True, True]
    with pytest.raises(ValueError):
        active_minutes(np.array([70, 65]), np.ones(2), 3, 3)
    assert not active_minutes(np.array([], int), np.array([]), 3, 3).any()


def test_one_event_with_a_pause_and_another_resident():
    on = np.zeros(36, bool)
    for a, b in [(3, 5), (7, 10), (14, 17), (27, 29)]:
        on[a:b] = True
    v = Visits(np.array([2, 13]), np.array([11, 20]), np.array([1, 0]))
    raw, mostly, joined = segmentation(on, v, [0, 2, 4])
    assert raw["matched"] == 2 and raw["duplicates"] == 1 and raw["extra"] == 1
    assert mostly["matched"] == 2 and mostly["duplicates"] == 0 and mostly["extra"] == 1
    assert joined["matched"] == 1 and joined["other_person"] == 1 and joined["merged_without_hit"] == 1
    assert segmentation(~np.ones(25, bool), v, [0])[0]["no_raw_start"] == 2


def test_coverage_is_censored_on_both_edges():
    v = Visits(np.array([0, 10, 21]), np.array([6, 15, 26]), np.array([0, 1, 0]))
    x = np.zeros(26, bool)
    x[[2, 12, 23]] = True
    row = segmentation(x, v, [1])[0]
    assert row["censored"] == 2 and row["episodes"] == row["matched"] == row["starts"] == 1


def test_no_rewrite_of_visit_or_water_totals(building):
    base = building.loads
    occupied = (base.life.task == SHOWER).any(axis=0)
    v = Visits.from_life(base.life)
    d = water_patterns(base, v)
    original, timed, fixture = d.values()
    assert original is base and fixture.life is base.life
    assert np.array_equal(timed[SHOWER_METER] > 0, fixture[SHOWER_METER] > 0)
    assert np.any((fixture[SHOWER_METER] == 0) & occupied)
    for opt in d.values():
        assert not opt[SHOWER_METER][~occupied].any()
        assert np.allclose(opt[WATER] - opt[SHOWER_METER], base[WATER] - base[SHOWER_METER], atol=2e-6)
        assert all(np.any(opt[SHOWER_METER][a:z] > 0) for a, z in zip(v.start, v.end, strict=True))


def test_projected_meter_matches_full_gateway(building, seen):
    ids = seen.channels()
    projection = dict(receipts(building))
    assert set(projection) == set(ids) & {WATER, SHOWER_METER}
    assert projection
    for name, packets in projection.items():
        assert np.array_equal(packets, seen.packets[seen.packets["channel"] == ids[name]])
    assert len(homes()) == 128
