import numpy as np
import pandas as pd
import pytest

from familytrace.chains import activity_metrics
from familytrace.cohort import cases
from familytrace.contrast import compare, delivery, intervals, ratio, weights
from familytrace.ledger import validate_summary
from familytrace.nights import audit
from familytrace.panel import analyse, minute_panel


def test_denominators_and_bootstrap():
    weights_3 = weights(3)
    assert np.array_equal(weights_3, weights(3))
    assert (weights_3[0] == 1).all() and (weights_3.sum(axis=1) == 3).all()
    prop = ratio(weights_3 @ np.array([1, 0, 0]), weights_3 @ np.array([1, 9, 0]))
    assert prop[0] == 0.1 and np.isnan(prop).any()
    assert intervals(prop)[2] == np.isfinite(prop[1:]).sum()
    assert intervals(prop - prop)[:2] == (0, 0)


def test_packet_accounting_and_corruption(building, seen):
    p = minute_panel(building)
    summary = analyse(p)[0] | activity_metrics(p, building, seen)
    validate_summary(summary, seen.diagnostics)
    with pytest.raises(ValueError, match="packet reconciliation"):
        validate_summary(summary, [seen.diagnostics[0] | dict(attempts=-1), *seen.diagnostics[1:]])
    with pytest.raises(ValueError, match="event reconciliation"):
        validate_summary(summary | dict(trio=0, visible_chain=2), seen.diagnostics)
    channels = pd.DataFrame(seen.diagnostics).assign(panel="x", home="example")
    for dimension in ("name", "link"):
        x = delivery(channels, dimension)
        assert x.attempts.sum() == x.outage_lost.sum() + x.radio_lost.sum() + x.pending.sum() + len(
            seen.packets
        )
        assert np.isclose(x.latency_s @ x.received, x.latency_sum.sum())


def test_paired_guard():
    data = pd.DataFrame(
        [
            dict(panel=k, home=h)
            for k, h in zip(["prior", "paired", "replication"], ["A", "B", "C"], strict=True)
        ]
    )
    with pytest.raises(ValueError, match="unpaired home"):
        compare(data, None)


def test_trip_night_can_reverse_sign():
    home = next(c for c in cases("paired") if c.key == "H0451")
    row = audit(home)
    assert row["dates"] == "10 321"
    assert row["sign_changed"] and not row["tail_changed"]
    assert -1 < row["all_minutes"] < 0 < row["home_minutes"] < 1
    with pytest.raises(ValueError):
        audit(cases("replication")[0])
