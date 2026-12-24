"""Read-only review of a synthetic 21:05 opportunity. No delivery or device interface."""

from __future__ import annotations

from math import isfinite

D2 = 300  # seconds after playback, ten minutes after the reported end of bathing
FOLLOW = 120  # minutes after D2
RATING_HOURS = 72
SLOTS = 4
MIN_PROBABILITY = 0.05
ACTIONS = ("quiet", "remind")
# Each binary condition is represented as an observation, not a model prediction.
REQUIRED = {
    "trial_consent": True,
    "known_member": True,
    "same_binding": True,
    "fresh": True,
    "playing": True,
    "heating": True,
    "occupied": False,
    "water": False,
    "drying": False,
    "paused": False,
    "keep": False,
    "declined": False,
    "already_attempted": False,
}
REASONS = ("open", *REQUIRED)
FEATURES = (
    "prior_late",
    "prior_reopened",
    "prior_missed",
    "preference_off",
    "prior_rated",
    "quiet_room",
    "direct_return",
    "long_film",
    "weekend",
    "interrupted",
    "watching_together",
    "cool",
    "weak_link",
    "extra_guest",
    "humidity_falling",
    "recent_manual",
)
# All counts are visible before D2. No family id, assignment or response enters a learner.
DELIVERY = ("quiet", "not_sent", "failed", "delivered", "read")


def gate(facts):
    """Name the first failed requirement. Missing or truthy is not verified."""
    if not isinstance(facts, dict):
        return "unknown"
    for key, required in REQUIRED.items():
        if facts.get(key) is not required:
            return key
    return "open"


def overlap(p):
    """Require both actions to be feasible at this context, before examining outcomes."""
    if type(p) not in (int, float) or not isfinite(p) or not 0 <= p <= 1:
        return "unknown_probability"
    if p in (0, 1):
        return "no_overlap"
    if p < MIN_PROBABILITY or p > 1 - MIN_PROBABILITY:
        return "weak_overlap"
    return "supported"


def review_decision(row):
    """Check necessary support conditions, not exchangeability or available endpoints.

    Only a binary decision with known eligible options has a unique complementary
    probability. Delivery never changes the probability of the logged choice.
    """
    if row.get("ran") is not True:
        return "not_run", None
    if row.get("trigger") != "check" or row.get("choice") not in ACTIONS:
        return "outside_trial", None
    available = row.get("options")
    if not isinstance(available, dict) or set(available) != set(ACTIONS):
        return "outside_trial", None
    if not all(available[k] == "eligible" for k in ACTIONS):
        return "blocked", None
    selected = row.get("probability")
    if type(selected) not in (int, float) or not 0 < selected <= 1:
        return "unknown_probability", None
    chance = selected if row["choice"] == "remind" else 1 - selected
    return overlap(chance), chance


def label(delivery, rating, delay_hours, as_of):
    """Return the explicit evaluation visible at this cutoff, or None.

    No rating is inferred from a receipt, a later shutdown or a missed delivery.
    """
    if delivery not in ("delivered", "read") or rating not in ("helpful", "bothered"):
        return None
    if any(type(t) is not int or t < 0 for t in (delay_hours, as_of)):
        return None
    if delay_hours > min(as_of, RATING_HOURS):
        return None
    return 1 if rating == "helpful" else -1
