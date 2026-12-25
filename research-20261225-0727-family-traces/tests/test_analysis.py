import numpy as np

from familytrace.chains import interrupt, paired_matches, sequence
from familytrace.cohort import cases
from familytrace.layout import DAY
from familytrace.panel import analyse, minute_panel, prior_panel


def test_no_invented_pickups():
    t = np.arange(100, dtype=int)
    watts = np.zeros(100)
    watts[3:42] = 920
    watts[21:25] = 310
    door = np.array([22])
    assert sequence(np.array([20, 31]), door, t, watts, 1).tolist() == [True, False]
    assert sequence(np.array([20]), np.array([19]), t, watts, 1).tolist() == [False]
    assert not sequence(np.array([20]), door, t, watts * 0, 1).any()
    assert not sequence(np.array([20]), door, t[:25], watts[:25], 1).any()
    assert paired_matches([1, 3, 20], [2, 400], 2) == 1


def test_two_clocks_and_counts(building, seen):
    p = minute_panel(building)
    row, hours, days = analyse(p)
    assert len(days["day"]) == p.case.days
    assert row["zeros"] + row["hits"] == row["scorable"] <= row["entry_days"] <= row["days"]
    assert row["zeros_late"] <= row["zeros_other"] <= row["zeros"]
    assert row["starts"] == days["starts"].sum()
    assert row["five_mode"] <= row["five_first"] <= row["five_any"]
    assert row["full"] <= row["again"] <= row["follow"] <= row["five_mode"]
    assert len(hours) == 48 and all(v["minutes"] <= v["active_days"] * 60 for v in hours)
    counts = interrupt(p, seen)
    assert counts["matched_chain"] <= counts["visible_chain"] <= counts["chain"] <= counts["rings"]
    assert counts["matched_chain"] <= counts["reported_chain"]
    assert counts["chain_stable"] <= counts["chain"]
    assert counts["chain"] > 0


def test_old_world_still_has_old_clock():
    old = prior_panel(cases("paired")[0])
    row, _, _ = analyse(old)
    assert old.step == 10 and len(old.mode) * 10 == 365 * DAY
    assert row["flat"] == row["washes"] > 0
    assert row["motion_shared"] == row["several_showers"] == row["cross_tv"] == 0
    assert row["home"] == "H0005"
