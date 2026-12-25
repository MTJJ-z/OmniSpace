import pytest

from homelearn.contracts import Action, Event, Mode, Origin
from homelearn.runtime import Cohort, read, save, writing


def test_seeds_independent_of_scheduling():
    a = Cohort("a", 10, 30, 42)
    b = Cohort("b", 11, 30, 42)
    c = Cohort("c", 10, 30, 42, partition="blind")
    assert a.seed_at(0) == b.seed_at(0)
    assert len({a.seed_at(1), a.seed_at(0), c.seed_at(0)}) == 3


def test_interrupted_write(tmp_path):
    path = tmp_path / "item.json"
    save(path, {"ok": 42})
    with pytest.raises(InterruptedError), writing(path) as tmp:
        tmp.write_text("...")
        raise InterruptedError
    assert read(path) == {"ok": 42}
    assert list(tmp_path.iterdir()) == [path]


def test_actions_and_timing():
    with pytest.raises(ValueError):
        Action(Mode.COOL, 92)
    with pytest.raises(ValueError):
        Action(Mode.OFF, 23)
    with pytest.raises(ValueError):
        Event(10, 9, "lamp", "state", 1, Origin.PERSON)
    with pytest.raises(ValueError):
        Event(10, 10, "lamp", "state", 1, Origin.CONTROL, "adult")
