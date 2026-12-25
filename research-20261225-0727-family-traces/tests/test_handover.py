from types import SimpleNamespace

import numpy as np
import pytest

from familytrace.bathing import Visits
from familytrace.handover import by_person
from familytrace.layout import IDLE, SHOWER


def test_handoff_has_two_owners_at_the_same_minute_boundary():
    life = SimpleNamespace(
        task=np.array([[IDLE, SHOWER, SHOWER, IDLE, IDLE], [IDLE, IDLE, IDLE, SHOWER, IDLE]]), members=2
    )
    with pytest.raises(ValueError, match="visit changed owner"):
        Visits.from_life(life)
    q = by_person(life)
    assert q.start.tolist() == [1, 3] and q.end.tolist() == [3, 4]
    assert q.owner.tolist() == [0, 1]


def test_after_a_return_the_owner_at_both_ends_is_not_enough():
    life = SimpleNamespace(
        task=np.array([[IDLE, SHOWER, IDLE, SHOWER, IDLE], [IDLE, IDLE, SHOWER, IDLE, IDLE]]), members=2
    )
    assert Visits.from_life(life).start.tolist() == [1]
    assert by_person(life).owner.tolist() == [0, 1, 0]
    life.task[0, 2] = SHOWER
    with pytest.raises(ValueError, match="simultaneous"):
        by_person(life)


def test_unchanged_when_no_one_switches(building):
    life = building.loads.life
    a = Visits.from_life(life)
    b = by_person(life)
    for key in ("start", "end", "owner"):
        np.testing.assert_array_equal(getattr(a, key), getattr(b, key))
    empty = SimpleNamespace(task=np.full((3, 8), IDLE), members=3)
    assert not len(by_person(empty).start)


def test_y0149_replay_works_without_moving_the_calendar():
    from familytrace.handover_audit import verify
    from familytrace.integrated import cases, worlds

    verify()
    c = cases("audit")[148]
    assert c.key == "Y0149"
    (before, after), _ = worlds(c)
    for d in (before, after):
        visits = by_person(d.life)
        t = 54511
        i = visits.start.searchsorted(t)
        assert visits.end[i - 1] == visits.start[i] == t
        assert visits.owner[i - 1 : i + 1].tolist() == [1, 2]
        flow = d["bath.shower.flow"]
        for j in (i - 1, i):
            assert np.any(flow[visits.start[j] : visits.end[j]] > 0)
