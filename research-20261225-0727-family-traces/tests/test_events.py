import numpy as np

from familytrace.concurrent import concurrent
from familytrace.diary import person_days, transitions
from familytrace.layout import DAY, rises
from familytrace.visibility import attribute, grid_test, interrupted, link


def test_no_double_matching_and_ordered_losses():
    assert link([0, 60, 400], np.array([61, 540])).tolist() == [0, -1, -1]
    truth = np.arange(6) * 1800
    q = dict(
        bell=truth[1:] + 5,
        door=truth[3:] + 120,
        stove=np.r_[truth[2:] + 60, truth[4:] + 300],
        power=np.array([200] * 4 + [1400] * 2),
        reports=truth[-1:] + 20,
    )
    order = np.argsort(q["stove"])
    for k in ("stove", "power"):
        q[k] = q[k][order]
    assert attribute(truth, q) == dict(
        absent=0, no_bell=1, no_low=1, no_door=1, no_high=1, ordering=1, matched=1
    )
    assert attribute(truth, None)["absent"] == 6


def test_polling_is_partition_of_replayed_events(building):
    d = building.loads
    rings, matches, owners = interrupted(d)
    assert len(rings) > 0 and owners.any()
    rows = grid_test(d, rings, matches)
    for step in [1, 2, 5, 10]:
        lines = [q for q in rows if q["step"] == step]
        assert len(lines) == step
        assert sum(q["sampled"] for q in lines) == len(rings)
        assert sum(q["sampled_chains"] for q in lines) == matches.sum()
        assert all(q["recovered"] <= q["sampled_chains"] for q in lines)
    assert rows[0]["recovered"] == matches.sum()


def test_diary_and_joint_masks(building):
    d = building.loads
    life = d.life
    total, *parts = person_days(life)
    assert total["person_days"] == life.case.days * life.members
    for k, val in total.items():
        if k != "scope":
            assert sum(p[k] for p in parts) == val
    for p in (total, *parts):
        assert p["no_meal"] + p["one_meal"] + p["at_least_two"] == p["person_days"]
        assert p["home_minutes"] <= p["person_days"] * DAY
    x, times = transitions(d)
    assert x["different_member"] == len(times["other_person_shower"])
    assert len(times["shower_duration"]) <= len(rises(d["bath.shower.flow"] > 0))
    spans = concurrent(building)
    for k in ["minutes", "days"]:
        assert (
            spans["both_and_light"][k]
            <= spans["both"][k]
            <= spans["empty_bed_heat"][k]
            <= spans["shared_supper"][k]
        )
        assert spans["both"][k] <= spans["water_after_bath"][k]
        assert spans["heating_empty_room"][k] <= spans["air_on_empty_room"][k]
