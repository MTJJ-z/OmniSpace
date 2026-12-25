"""Independent checks from published counts and, locally, the underlying decision files."""

import duckdb
import numpy as np
import pandas as pd
import pytest
from homelearn.contracts import DAY

from realism.evaluate import BASE
from realism.report import EVIDENCE, MAIN, verify


def summary(name):
    return pd.read_csv(EVIDENCE / (name + ".csv"))


def test_evidence_reconciles():
    verify()
    streaks = summary("streaks").set_index("variant")
    status = summary("daily_status").set_index("variant")
    for name in MAIN:
        row = streaks.loc[name]
        assert status.loc[name].sum() == row.days == 365 * row.homes
        assert status.loc[name, "no_start"] + status.loc[name, "start"] == row.valid
        assert row.windows == row.homes * 361
    for row in summary("predictions").itertuples():
        assert row.hit <= row.correct <= row.modes <= row.starts <= row.n
        if row.rule == "rolling":
            assert row.n + row.missing <= row.eligible
        else:
            assert row.qualified == streaks.loc[row.variant, "homes_" + row.rule]
            assert row.n + row.missing == row.matched
    metrics = summary("benchmarks").set_index("metric")
    for mode, rows in summary("hourly").groupby("mode"):
        assert rows.hour.to_list() == list(range(24))
        for variant in MAIN:
            mean_error = abs(rows[variant + "_pct"] - rows.reference_pct).mean()
            assert mean_error == pytest.approx(metrics.loc[mode + "_mae_days", variant])
    assert summary("station_years").shape[0] == 30


def test_separate_example():
    pre, post = summary("H0007_before"), summary("H0007_after")
    assert set(pre.columns) & set(post.columns) == {"day"}
    assert pre.day.tolist() == post.day.tolist() == list(range(336, 342))
    assert post.start.tolist() == [1, 1, 1, 1, 1, 0]
    assert post["mode"][:5].eq(0).all() and np.isnan(post.setpoint.iloc[-1])
    assert abs(pre.indoor.iloc[-2] - pre.indoor.iloc[-1]) <= 2
    assert abs(pre.tick.iloc[-1] % DAY - pre.tick.iloc[-2] % DAY) <= 9
    assert post.start_ready.iloc[-2] < pre.tick.iloc[-1]


@pytest.mark.skipif(not (BASE / "manifest.json").exists(), reason="requires local paired worlds")
@pytest.mark.parametrize("variant", MAIN)
def test_raw_windows_by_sql(variant):
    files = (BASE / variant / "examples" / "H*.parquet").as_posix()
    with duckdb.connect(":memory:") as db:
        observed = db.execute(
            """
          WITH data AS (SELECT filename, day, start, mode, setpoint
                        FROM read_parquet(?, filename=true)),
               r AS (SELECT filename, day,
                        count(start) OVER w AS n, sum(start) OVER w AS on_count,
                        min(mode) OVER w = max(mode) OVER w AS same_mode,
                        min(setpoint) OVER w = max(setpoint) OVER w AS same_setting
                     FROM data WINDOW w AS
                       (PARTITION BY filename ORDER BY day RANGE BETWEEN 4 PRECEDING AND CURRENT ROW))
          SELECT count(*), count(*) FILTER (n=5),
            count(*) FILTER (on_count=5 AND same_mode),
            count(*) FILTER (on_count=5 AND same_mode AND same_setting),
            count(DISTINCT filename) FILTER (on_count=5 AND same_mode)
          FROM r
        """,
            [files],
        ).fetchone()
    row = summary("streaks").set_index("variant").loc[variant]
    assert observed == (row.days, row.valid5, row.mode5, row.exact5, row.homes_mode5)
