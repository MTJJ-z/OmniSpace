from types import SimpleNamespace

import numpy as np

from familytrace import receiptreport
from familytrace.observer import DAY_S, candidate_edits, evenings, sequences
from familytrace.receiptcheck import missed_stops, score_windows
from familytrace.sensors import DTYPE


def packets(pairs):
    return np.array([(t, 0, 1_000_000 - t, v) for t, v in pairs], dtype=DTYPE)


def test_message_order_and_cross_channel_stop():
    temp = packets([(1, 25), (184, 27), (270, 26)])
    mode = packets([(2, 1), (62, 0), (200, 1)])
    idx, flags = candidate_edits(temp, mode)
    assert idx.tolist() == [1, 2]
    assert flags["no_intervening_stop"].tolist() == [False, True]
    assert flags["latest_mode_on"].tolist() == [False, True]
    b = SimpleNamespace(op=lambda x: np.array([25, 0, 0, 27, 26, 26]))
    first, *_, both = missed_stops(b, temp, idx, flags)
    assert first["unmatched_with_off"] == 1
    assert first["matched"] == both["matched"] == 1
    assert both["reports"] == 1


def test_only_receipts_by_deadline_and_first_start_count():
    t = 18 * 3600
    mode = packets([(t - 5, 0), (t, 1), (t + 300, 0), (t + 350, 1)])
    assert not evenings(mode, packets([(t + 121, 25), (t + 355, 24)]))
    assert not evenings(mode, packets([(t - 121, 25)]))
    good = evenings(mode, packets([(t + 120, 25), (t + 121, 26)]))
    assert len(good) == 1 and good[0]["value"] == 25 and good[0]["ready"] == t + 120
    assert good == evenings(mode[:2], packets([(t + 120, 25)]))


def test_first_window_overlap_and_incomplete_truth():
    records = [dict(t=day * DAY_S + 65500, day=day, mode=1, value=25) for day in range(6)]
    spans = {5: list(sequences(records, 5))}
    assert spans[5] == [0, 1]
    marked = [dict(person=i) for i in (1, 2, 1, 2, 1, 0)]
    [counts], example = score_windows(records, marked, spans, "mock")
    assert (counts["mixed"], counts["first_mixed"], counts["unclear"]) == (1, 1, 1)
    assert len(example) == 5
    records[2]["value"] = 27
    assert list(sequences(records, 5)) == []
    for i, r in enumerate(records):
        r.update(t=r["t"] + i * 1800, value=25)
    assert list(sequences(records, 5)) == []


def test_receipt_tables():
    receiptreport.verify()
