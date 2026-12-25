import pandas as pd

from familytrace import fieldcheck, followup, waterstudy
from familytrace.report import EVIDENCE


def test_supplementary_batches_are_independently_verifiable():
    followup.verify()
    fieldcheck.verify()
    waterstudy.verify()


def test_controls_keep_real_interruptions_and_instrumentation_fixed():
    x = pd.read_csv(EVIDENCE / "followup_interruptions.csv").set_index("arm")
    assert (
        x.loc["base", ["same_actor", "installed", "receivable"]]
        == x.loc["shared", ["same_actor", "installed", "receivable"]]
    ).all()
    for limit in (25, 42):
        assert (x[f"hits_{limit}"] <= x[f"reports_{limit}"]).all()
        assert (x[f"hits_{limit}"] <= x.receivable).all()
    y = pd.read_csv(EVIDENCE / "diary_timing.csv").set_index("arm")
    extra = pd.read_csv(EVIDENCE / "followup_meals.csv").iloc[0]
    assert y.loc["shared", "bells"] - y.loc["base", "bells"] == extra.delivery_bell
    assert y.multi_days.nunique() == 1
    assert y.loc["shared", "shared_days"] >= y.loc["base", "shared_days"]
