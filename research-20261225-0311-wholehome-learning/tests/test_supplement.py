import pytest

from homelearn.channels import Channel
from homelearn.reports.channels import Field
from homelearn.reports.supplement import distinct_history, need_bucket, ratio_difference


def test_distinct_training_subsets_match_the_future():
    common = {"group": "cool", "model": "median", "test_days": [4, 5], "actual": [25, 26]}
    records = []
    for key in ("A", "B"):
        for arm in ("mixed", "specific"):
            changes = key == "B" and arm == "specific"
            records.append(
                {
                    **common,
                    "home": key,
                    "features": arm,
                    "loss": 0.5 if changes else 1.5,
                    "train_days": [0, 3] if changes else [1, 3],
                }
            )
    [result] = distinct_history(records)
    assert (result["eligible"], result["different"], result["delta"]) == (2, 1, -1)
    records[-1]["test_days"] = [5, 6]
    with pytest.raises(ValueError, match="different futures"):
        distinct_history(records)


def test_demand_breakdown_is_exhaustive_and_separates_unwanted_starts():
    day = {"eligible": True, "action": "cool", "version": 1, "target": 26}
    wish = {"mode": "cool", "target": 25}
    assert need_bucket(day, wish) == "successful"
    assert need_bucket(day, dict(wish, target=24)) == "target_miss"
    assert need_bucket(day, dict(wish, mode="heat")) == "mode_miss"
    assert need_bucket(day, dict(wish, mode="off")) == "unwanted"
    parked = dict(day, action="off")
    assert need_bucket(parked, dict(wish, mode="off")) == "no_demand"
    assert need_bucket(parked, wish) == "not_triggered"
    assert need_bucket(dict(parked, version=None), wish) == "no_approval"
    assert need_bucket(dict(parked, eligible=False, version=None), wish) == "no_cue"


def test_pooled_coverage_preserves_unequal_denominators():
    def row(key, n, d):
        return {"key": key, "counts": {"hits": n, "total": d}}

    one = [row("one", 1, 10), row("two", 4, 4), row("three", 0, 0)]
    other = [row("one", 0, 10), row("two", 3, 4), row("three", 0, 0)]
    result = ratio_difference(one, other, "hits", "total")
    assert result["delta"] == pytest.approx(2 / 14)
    assert result["lower"] <= result["delta"] <= result["upper"]
    assert result["draws"] < 2000
    assert ratio_difference(one, one, "hits", "total")["lower"] == 0
    with pytest.raises(ValueError, match="unmatched"):
        ratio_difference(one, other[::-1], "hits", "total")


def test_optional_sampling_denominator_excludes_non_visit_ticks():
    sensor = Field(Channel("°C", scale=10, every=3))
    sensor.add(10, 3, -5, 223)
    sensor.add(9, 3, 233, 233)
    rec = sensor.summary("living.air.temp")
    assert rec["missing"] == pytest.approx(1 / 7)
    assert rec["varying_homes"] == 1
    assert (rec["low"], rec["high"]) == (-0.5, 23.3)
    with pytest.raises(ValueError, match="cadence"):
        sensor.add(11, 5, 40, 81)
