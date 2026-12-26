from dataclasses import replace

import numpy as np
import pytest

from familytrace import reconsider
from familytrace.adjustments import changes, messages, reconcile
from familytrace.building import ACTOR, SET
from familytrace.cohort import cases
from familytrace.evenings import revise
from familytrace.integrated import worlds
from familytrace.layout import BED, EAT, SLEEP
from familytrace.sensors import DTYPE, observe
from familytrace.variant import cohort, parity
from familytrace.variation import choices, integrate


@pytest.fixture(scope="module")
def flexible():
    (_, d), plans = worlds(cases("development")[0])
    new, log = revise(d, plans)
    return d, new, log


def test_separate_cohorts():
    probe = {c.seed for c in cohort("probe")}
    study = {c.seed for c in cohort("study")}
    assert not probe & study
    assert len(probe) == 8 and len(study) == 192


def test_alternative_evening_preserves_room_and_meal_budget(flexible):
    d, new, log = flexible
    assert log["portions"] >= 0 and log["wait_min"] >= 4 * log["portions"]
    assert np.array_equal(d.life.zone, new.life.zone)
    assert np.array_equal((d.life.task == EAT).sum(axis=1), (new.life.task == EAT).sum(axis=1))
    assert np.array_equal(choices(d.life), choices(new.life))
    assert not np.shares_memory(d.heat, new.heat)
    assert not np.shares_memory(d.life.task, new.life.task)


def test_original_and_reference_solver_are_exactly_equal(flexible):
    _, d, _ = flexible
    requests = choices(d.life)
    original = integrate(d, requests)
    replica, who = reconsider.solve(d, requests, reference=True)
    parity(original, replica)
    assert np.array_equal(changes(original.op(SET)), np.flatnonzero(who))
    with pytest.raises(ValueError, match="power balance"):
        parity(original, replace(replica, electricity={}))


def test_delivered_telemetry_omits_command_author(flexible):
    _, d, _ = flexible
    b, who = reconsider.solve(d, choices(d.life))
    t = np.flatnonzero(who)
    i = who[t] - 1
    assert (d.life.zone[i, t] == BED).all() and (d.life.task[i, t] != SLEEP).all()
    assert not (b.op(ACTOR)[t] > 0).any()
    packet = messages(b)
    reports = observe(b)
    idx = reports.channels().get("bedroom.ac.target")
    if packet is not None:
        np.testing.assert_array_equal(packet, reports.packets[reports.packets["channel"] == idx])
    else:
        assert idx is None
    assert "actor" not in reports.channels()


def test_remote_follows_current_occupant_and_temperature():
    # A second person can be colder than the first. Repeating their preferred setting is a no-op.
    row = np.array([20, 1, 27, 23, 0.9, 0.1])
    assert reconsider.reconsider(row, 1, 25, 22, 55) == 26
    assert reconsider.reconsider(row, 1, 27, 22, 55) == 27
    assert reconsider.reconsider(row, 2, 25, 27, 55) == 24
    row[5] = 0.999
    assert reconsider.reconsider(row, 1, 25, 22, 55) == 25


def test_receipt_scoring_uses_no_future_truth_or_reused_change():
    actual = np.array([0, 27, 27, 26, 26, 0, 25, 0])
    packets = np.array(
        [
            (65, 0, 0, 27),
            (179, 0, 180, 26),
            (182, 0, 181, 27),
            (300, 0, 180, 26),
            (306, 0, 181, 27),
            (308, 0, 182, 26),
        ],
        dtype=DTYPE,
    )
    assert changes(actual).tolist() == [3]
    assert reconcile(actual, packets[:2], 600)["linked"] == 0
    assert reconcile(actual, packets, 119)["linked"] == 0
    assert reconcile(actual, packets, 120)["linked"] == 1
    assert reconcile(actual, packets, 600)["linked"] == 1
    assert reconcile(actual, packets, 600)["reported"] == 5
    assert reconcile(actual, None, 600)["equipped"] == 0
    assert reconcile(actual, None, 600)["all_edits"] == 1
