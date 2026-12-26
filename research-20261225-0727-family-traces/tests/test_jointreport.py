import numpy as np
import pandas as pd

from familytrace.jointreport import by_size
from familytrace.jointreport import verify as check_joint
from familytrace.rhythmreport import comparisons
from familytrace.rhythmreport import verify as check_rhythm


def test_reweighted_bootstrap_rejects_draws_without_a_size_class():
    x = pd.DataFrame({"size": [1, 2, 3, 3]})
    weights = np.array([[1, 1, 1, 1], [1, 3, 0, 0], [1, 2, 1, 0]])
    w = by_size(x, weights)
    np.testing.assert_allclose(w[0], [17, 84, 57, 57])
    assert np.isnan(w[1].sum())
    np.testing.assert_allclose(w[2], [17, 84, 114, 0])


def test_identity_controls_exclude_self_and_use_consistent_denominators():
    df = pd.DataFrame(
        [
            dict(home=home, member=i, members=2, half=t, value=v, total=10)
            for home, choices in {"ha": [1, 6], "hb": [4, 9]}.items()
            for i, v in enumerate(choices)
            for t in (0, 1)
        ]
    )
    result = pd.DataFrame(comparisons(df, "value", "total"))
    assert result.own.eq(0).all()
    np.testing.assert_allclose(result[result.control == "housemate"].other, 0.5)
    np.testing.assert_allclose(result[result.control == "other_home"].other, 0.3)
    df.loc[(df.home == "ha") & (df.member == 1) & (df.half == 0), "total"] = 0
    check = pd.DataFrame(comparisons(df, "value", "total"))
    assert not ((check.member == 1) & (check.control == "other_home")).any()


def test_integrated_evidence():
    check_joint()
    check_rhythm()
