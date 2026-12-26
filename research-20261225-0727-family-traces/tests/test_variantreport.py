import numpy as np
import pandas as pd

from familytrace import actions, variantreport
from familytrace.report import EVIDENCE


def test_study_agrees_with_frozen_episode_counts():
    variantreport.verify()
    actions.verify()
    actions_df = pd.read_csv(EVIDENCE / "variation_episodes.csv").set_index("arm")
    for k in ("scheduled", "flexible"):
        assert actions_df.at[k, "at_60"] == actions_df.at[k, "changes"]
        assert actions_df.at[k, "another"] == actions_df.at[k, "multiple"] == 0
    pair = pd.read_csv(EVIDENCE / "variation_ac.csv")
    for r in actions_df.itertuples():
        sub = pair[(pair.before == r.Index) & (pair.metric == "changed_run")]
        if not sub.empty:
            assert np.isclose(r.any_change / r.runs * 100, sub.start.item())
    v = pd.read_csv(EVIDENCE / "variation_visible.csv")
    assert v.groupby("arm").homes.nunique().eq(1).all()


def test_paired_percentages_weight_events_within_matching_households():
    g = pd.DataFrame(dict(changes=[0, 5], total=[1, 5]))
    w = np.array([[1, 1], [0, 2], [2, 0]])
    values = variantreport.rates(g, w, (("any", "changes", "total"),))
    np.testing.assert_allclose(values["any"], [500 / 6, 100, 0])
