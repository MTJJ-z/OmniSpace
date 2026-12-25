import numpy as np
import pandas as pd
import pytest
from homelearn.contracts import DAY

from realism.behavior import after_streak, counts, rolling, similar, stability, windows
from realism.evaluate import nights
from realism.replication import separate
from realism.report import wilson
from realism.weather_check import measure, parse


def history(n=9):
    days = np.arange(n)
    tick = days * DAY + 112
    return {
        "day": days,
        "tick": tick,
        "start_ready": tick + 7,
        "indoor": np.full(n, 28.0),
        "start": np.ones(n),
        "mode": np.zeros(n),
        "setpoint": np.full(n, 26.0),
        "eligibility": np.full(n, "eligible", dtype="<U20"),
    }


def test_calendar_gaps_vs_consecutive_observations():
    x = history()
    assert counts(x)["exact5"] == 5
    x["start"][4] = np.nan
    x["start_ready"][4] = -1
    result = counts(x)
    assert result["compressed5"] == 4 and result["mode5"] == 0 and result["valid5"] == 0
    with pytest.raises(ValueError):
        windows({k: np.delete(v, 4) for k, v in x.items()})


def test_streak_definitions():
    x = history(5)
    x["mode"][4] = 1
    assert counts(x)["start5"] == 1 and not counts(x)["mode5"]
    x["mode"][4] = 0
    x["setpoint"][4] += 1
    assert counts(x)["range1_5"] == 1 and not counts(x)["exact5"]
    x["setpoint"][4] -= 2
    x["setpoint"][0] += 1
    assert not counts(x)["range1_5"]
    x["start"][:] = 0
    assert counts(x)["off5"] and not counts(x)["start5"]


def test_first_match_does_not_skip_unknowns_or_select_by_label():
    x = history()
    x["indoor"][5] = 25.9
    x["start"][6] = np.nan
    x["start_ready"][6] = -1
    assert after_streak(x, "mode5") == {"qualified": 1, "matched": 1, "wait": 2, "missing": 1}
    x["start"][6] = 0
    assert after_streak(x, "mode5")["wrong_start"]
    x["start"][6] = 1
    x["mode"][6] = 1
    assert after_streak(x, "mode5")["correct"] == 0
    x["start_ready"][0] = x["tick"][6]
    with pytest.raises(ValueError):
        after_streak(x, "mode5")


def test_same_context_inclusive_and_fixed_horizon():
    x = history(36)
    x["indoor"][5] -= 2
    x["tick"][5] += 9
    assert similar(x, 4, 5)
    x["tick"][5] += 1
    assert not similar(x, 4, 5)
    x["indoor"][6:35] = 31
    assert after_streak(x, "mode5") == {"qualified": 1}
    x["indoor"][34] = 29
    assert after_streak(x, "mode5")["wait"] == 30


def test_time_cut_and_truncation_of_delayed_history():
    x = history(181)
    x["start"][:177] = 0
    x["start_ready"][179] = x["tick"][180] + 1
    x["start"][180] = 0
    result = rolling(x)
    assert result["eligible"] == 1 and result["brier"] == pytest.approx((2 / 5) ** 2)
    x["start"][179] = 0
    assert rolling(x) == result


def test_lag_matching_uses_nearest_older_same_mode():
    x = history()
    x["setpoint"][1] = 23
    assert stability(x)["week"] == {"pairs": 8, "exact": 6, "error": 6}
    assert stability(x)["month"]["pairs"] == 1


def test_sleep_crosses_midnight():
    asleep = np.zeros(3 * DAY, bool)
    asleep[140 : DAY + 40] = True
    asleep[2 * DAY + 2 : 2 * DAY + 39] = True
    on, wake = nights(asleep)
    assert on[:2].tolist() == [-40, 20] and wake[:2].tolist() == [400, 390]
    assert np.isnan(on[2])


def test_station_gaps_are_not_compressed(tmp_path):
    path = tmp_path / "station.dly"
    day = "  280H S"
    path.write_text(
        "CHM00058362202101TAVG" + day * 5 + "  280HXS" + "-9999   " + "  280H X" + day * 23 + "\n",
        encoding="ascii",
    )
    month = parse(path, "CHM00058362").loc["2021-01"]
    assert month.iloc[0] == 28 and month.isna().sum() == 3
    values = pd.Series([28.0, 29.0, 30.0, 28.0, 31.0, np.nan, 32.0, 33.0, 34.0, 35.0])
    result = measure(values, np.ones(10))
    assert result["warm5"] == result["windows"] == 1


def test_separate_replication_and_interval():
    separate()
    assert wilson(50, 87) == pytest.approx((0.469838874, 0.67326759))
