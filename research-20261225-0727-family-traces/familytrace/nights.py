"""Reconcile the frozen sleep metric with the earlier study's trip-day exclusion."""

import numpy as np
import pandas as pd
from homelearn.contracts import DAY
from homelearn.world.house import sample_profile
from realism.activities import itinerary
from realism.climate import month
from realism.evaluate import nights

from .cohort import cases


def social_lag(onset, wake, keep, free):
    def midpoint(group):
        ok = keep & group & np.isfinite(onset) & np.isfinite(wake)
        if ok.sum() < 2:
            raise ValueError("few nights")
        return (onset[ok].mean() + wake[ok].mean()) / 2

    return midpoint(free) - midpoint(~free)


def audit(case):
    if case.group != "paired":
        raise ValueError(case.group)
    p = sample_profile(case.key, case.seed, case.days)
    c = itinerary(p, case.seed, case.days)
    onset, wake = nights(c["sleep"])
    keep = np.isin(month(c["day_of_year"][::DAY]), [4, 5, 6, 7])
    free = np.isin(c["weekday"][::DAY], [4, 5])
    trip = c["trip"][::DAY]
    omitted = np.flatnonzero(keep & trip & np.isfinite(onset))
    all_nights = social_lag(onset, wake, keep, free)
    home_only = social_lag(onset, wake, keep & ~trip, free)
    return dict(
        home=case.key,
        all_minutes=all_nights,
        home_minutes=home_only,
        omitted=len(omitted),
        dates=" ".join(map(str, omitted)),
        sign_changed=(home_only < 0) != (all_nights < 0),
        tail_changed=(home_only > 60) != (all_nights > 60),
    )


def reconcile(homes):
    results = pd.DataFrame([audit(c) for c in cases("paired")]).set_index("home")
    prior = homes[homes.panel == "prior"].set_index("home").loc[results.index, "sjl"]
    if not np.allclose(prior, results.all_minutes, rtol=0, atol=1e-7):
        raise ValueError("sleep recomputation")
    historical = {
        "sjl_negative": 100 * results.home_minutes.lt(0).mean(),
        "sjl_over_60": 100 * results.home_minutes.gt(60).mean(),
    }
    return results.reset_index(), historical
