from pathlib import Path

import numpy as np
import pandas as pd
from homelearn.runtime import read

from familytrace.freshness import WINDOWS, candidate_age
from familytrace.replay import EVIDENCE, GROUPS, check_version
from familytrace.replay import verify as verify_events
from familytrace.report import checksum
from familytrace.report import verify as verify_reports
from familytrace.run import files
from familytrace.scenes import SCENES


def test_old_high_reading_keeps_its_age():
    t = 60 * 40
    args = (
        np.array([t]),
        np.array([t + 120]),
        np.array([t - 60 * 32, t + 61, t + 300]),
        np.array([1800, 300, 1500]),
    )
    assert candidate_age(*args).tolist() == [32]
    assert np.isinf(candidate_age(args[0], args[1], args[2][1:], args[3][1:])).all()


def test_offline_consistency():
    verify_reports()
    verify_events()
    events = read(EVIDENCE / "events.json")
    stamp = read(EVIDENCE / "freshness.json")
    assert stamp["audit"] == check_version() and stamp["parents"] == events["parents"]
    assert stamp["source"] == files(("freshness",))
    assert stamp["table"] == checksum(EVIDENCE / "freshness.csv")
    assert set(SCENES) <= events["anchors"].keys()
    rates = pd.read_csv(EVIDENCE / "freshness.csv")
    reasons = pd.read_csv(EVIDENCE / "event_reason.csv").set_index("panel")
    history = pd.read_csv(EVIDENCE / "event_counts.csv").set_index("panel")
    for g in GROUPS:
        rows = rates[rates.panel == g]
        assert list(rows.window) == list(WINDOWS)
        assert rows.matched.is_monotonic_increasing
        assert rows.actor_matches.is_monotonic_increasing
        assert rows.loc[rows.window == 25, "matched"].item() == reasons.loc[g, "matched"]
        assert rows.loc[rows.window == 25, "actor_matches"].item() == history.loc[g, "same_report"]
        assert (rows.matched + rows.other == rows.reports).all()


def test_no_machine_paths_in_manifest():
    for path in EVIDENCE.glob("*.json"):
        # Machine-specific absolute host paths do not belong in reproducibility metadata.
        assert str(Path.home()).lower() not in str(read(path)).lower()
