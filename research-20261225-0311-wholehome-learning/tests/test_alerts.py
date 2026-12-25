import numpy as np

from homelearn.reports.alerts import inspect, signals, summarize


def test_current_or_future_response_cannot_warn_of_its_own_mistake():
    days = [
        {"day": i, "version": 1, "action": "cool", "target": 25, "origin": "adjust"} for i in range(29)
    ]
    truth = [{"mode": "cool", "target": 21}] * len(days)
    for i in range(5, 27):
        days[i]["action"] = "off"
    days[28]["version"] = 2
    assert list(signals(days)) == [(0, 0), (1, 1), (2, 2), (3, 3), (4, 3), (27, 0), (28, 0)]
    days[2]["origin"] = "policy_only"
    days[3]["origin"] = "quick_stop"
    assert list(signals(days))[:5] == [(0, 0), (1, 1), (2, 2), (3, 2), (4, 2)]
    info = inspect(days, truth)
    rows = summarize(np.array([info, info]))
    assert rows[0]["actions"] == rows[0]["misses"] == 14
    assert rows[2]["actions"] == 6 and rows[2]["silent_misses"] == 2
    assert rows[2]["risk"] == 1 and rows[2]["visible_rate"] == 4 / 6
    assert rows[3]["risk"] is None and rows[3]["homes"] == 0
