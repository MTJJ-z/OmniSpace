"""Guards precede model inference, even in the last slot."""

import unittest

from omni import d2
from omni.d2_policy import ARMS, MODELS, SCHEMA, decide


class Shadow(unittest.TestCase):
    def test_all_arms_reject_missing_and_ineligible(self):
        values = [0] * len(d2.FEATURES)
        for arm in ARMS:
            for j in range(d2.SLOTS):
                for k, v in d2.REQUIRED.items():
                    for alternate in (int(v), None, not v):
                        result = decide(None, arm, values, d2.REQUIRED | {k: alternate}, j, 0)
                        self.assertEqual(result, dict(pick=False, reason=k))
                self.assertEqual(
                    decide(None, arm, values, d2.REQUIRED, j, 0, used=True),
                    dict(pick=False, reason="spent"),
                )
                self.assertEqual(
                    decide(None, arm, values + [1], d2.REQUIRED, j, 0),
                    dict(pick=False, reason="missing"),
                )
                if arm in MODELS:
                    self.assertEqual(
                        decide(None, arm, values, d2.REQUIRED, j, 0),
                        dict(pick=False, reason="no_model"),
                    )
        for invalid in (-1, d2.SLOTS, True):
            with self.assertRaises(ValueError):
                decide(None, "uniform", values, d2.REQUIRED, invalid, 0)

    def test_use_history_without_a_model_and_do_not_override_pause(self):
        x = dict.fromkeys(d2.FEATURES, 0)

        def act(**changes):
            return decide(None, "agent", list((x | changes).values()), d2.REQUIRED, 0, 2)["pick"]

        self.assertFalse(act())
        self.assertFalse(act(prior_late=4))
        self.assertTrue(act(prior_late=4, preference_off=1))
        self.assertFalse(act(prior_late=4, preference_off=1, interrupted=1))
        self.assertFalse(act(prior_late=8, preference_off=1))
        self.assertFalse(
            decide(None, "first", list(x.values()), d2.REQUIRED | dict(paused=True), 0, 2)["pick"]
        )

    def test_inconsistent_model_returns_no_suggestion(self):
        b = dict(
            format=SCHEMA,
            features=list(d2.FEATURES),
            heads={
                k: dict(rate=0.5)
                for k in ("quiet", "remind", "linear_quiet", "linear_remind", "helpful", "contrast")
            },
        )
        x = [0] * len(d2.FEATURES)
        for tree in (
            [[0, 0, 0, 1, 0], [1, 0, 0, 0, 1]],
            [[-1, 0, 1, 2, 0]],
            [[1, float("nan"), 1, 2, 0]],
            [],
        ):
            b["heads"]["quiet"] = {"trees": [tree], "bias": 1}
            self.assertEqual(
                decide(b, "trees", x, d2.REQUIRED, 3, 3), dict(pick=False, reason="no_model")
            )
