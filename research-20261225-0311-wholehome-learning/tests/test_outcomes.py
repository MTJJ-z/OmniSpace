import pytest

from homelearn.reports.outcomes import calibrate, compare, inspect


def test_same_number_of_hits_can_cover_completely_different_dates():
    first = ({0: ("cool", 26), 1: ("cool", 27)}, {0}, [])
    second = ({1: ("cool", 25), 2: ("heat", 22)}, {2}, [])
    r = compare("h", first, second)
    assert r["same_hit_count"] and not r["same_hit_days"]
    assert r["both_hit"] == 0 and r["only_statistics_hit"] == r["only_tabpfn_hit"] == 1
    assert r["different_command"] == 1 and r["either_on"] == 3


def test_review_cannot_count_as_a_hit():
    wishes = [{"day": 0, "mode": "off", "target": None}, {"day": 1, "mode": "cool", "target": 25}]
    days = [
        {"day": 0, "action": "off", "target": None, "offer": True, "reply": "accept"},
        {"day": 1, "action": "cool", "target": 24, "offer": False, "reply": None},
    ]
    _, hits, offers = inspect({"days": days}, wishes)
    assert hits == {1} and offers == [(0, "accept")]
    with pytest.raises(ValueError, match="unordered"):
        inspect({"days": days}, wishes[::-1])


def test_approved_perfect_prediction_can_diverge_on_next_window():
    measurements = [
        {"version": 1, "screen": 1, "before": 1, "after": 0.5, "delay": 14},
        {"version": 2, "screen": 0.88, "before": 5 / 6, "after": 5 / 6, "delay": 8},
    ]
    bins = calibrate([{"matched": measurements}])
    assert bins["100"]["after"] == 0.5 and bins["80to90"]["n"] == 1
    assert bins["all"]["next_six_median_days"] == 11 and bins["all"]["n"] == 2
