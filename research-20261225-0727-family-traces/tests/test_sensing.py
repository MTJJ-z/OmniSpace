import numpy as np
import pytest

from familytrace.contract import check_names, publish, verify_public
from familytrace.sensors import _attempts, _recovery, motion, observe


@pytest.mark.parametrize(
    "name",
    [
        "home.occupancy.p1",
        "bedroom.presence.count",
        "bedroom.air.exchange",
        "home.actor.uid",
        "home.member.task",
    ],
)
def test_no_private_channels(name):
    with pytest.raises(ValueError):
        check_names([name])


def test_timing_and_restore():
    y = np.zeros(32, "f4")
    y[7:10] = 1.0
    lost = np.zeros(32, bool)
    lost[9:12] = True
    lost[28:] = True
    recovery, starts, ends = _recovery(lost)
    assert recovery[11] == 12 and recovery[30] == 32
    assert list(ends) == [12, 32]
    restore = np.zeros(len(lost), bool)
    restore[12] = True
    assert list(_attempts(y, 1, 10, 0.5, 0, restore)) == [0, 7, 10, 12, 22]


def test_no_future_receipts(seen):
    p = seen.packets
    assert not len(seen.visible(-1))
    for t in (1, 20, 17000, int(p["received_s"][-1]) - 60):
        assert np.array_equal(seen.visible(t), p[p["received_s"] <= t])
    for row in seen.diagnostics:
        assert row["attempts"] == sum(
            row[k] for k in ("outage_lost", "radio_lost", "pending", "received")
        )
        assert row["received"] >= row["buffered"]
        assert row["disconnects"] >= row["restores"] >= row["prompt"]


def test_anonymous_roundtrip(tmp_path, building, seen):
    hashes = publish(tmp_path, seen)
    assert verify_public(tmp_path, building.loads.life.n * 60, hashes) == len(seen.packets)
    assert np.array_equal(seen.packets, observe(building).packets)
    (tmp_path / "truth").write_text("hidden")
    with pytest.raises(ValueError):
        verify_public(tmp_path, building.loads.life.n * 60, hashes)


def test_motion_is_body_specific(building):
    # A sleeping person has no vote against a second moving occupant.
    from copy import copy

    b = copy(building)
    b.loads = copy(building.loads)
    b.loads.occupied = np.full_like(building.loads.occupied, 2)
    b.loads.awake = np.ones_like(building.loads.awake)
    b.loads.active = np.ones_like(building.loads.active)
    moving = motion(b, 1)
    b.loads.active.fill(0)
    seated = motion(b, 1)
    assert moving.mean() > 0.38 and seated.mean() < 0.12
