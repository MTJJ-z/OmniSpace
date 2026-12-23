import unittest
from copy import deepcopy

import numpy as np

from omni.memory import DAY
from omni.preference import hypothesize
from omni.series import frame, sequence

from .heads import fit
from .inquiries import path
from .policies import compare_policy


def events(n=6):
    now = frame(
        dict(heating=True, water=False, playing=True, door=False, drying=False, bath_occupied=False)
    )
    sample = sequence([], [now] * 3)
    data = {"x": np.asarray([sample] * n, dtype="f"), "day": np.arange(n)}
    for k in ("home", "member", "paused", "exception", "revoked"):
        data[k] = np.zeros(n, int)
    for k, v in (
        ("version", 1),
        ("responds", 1),
        ("end_age", 12),
        ("app_open", 1),
        ("preference", 2),
        ("reply_delay", DAY),
    ):
        data[k] = np.full(n, v, int)
    return data


def history(d, arm="fixed"):
    return path(d, "val_time", arm, limit=1)


class Inquiries(unittest.TestCase):
    def test_delay_uses_release_version(self):
        d = events()
        d["version"][1:] = 2
        d["reply_delay"][:] = DAY - 1
        rows, counts = history(d)
        self.assertEqual(counts["unique_confirmations"], 1)
        self.assertEqual(counts["rejected"], 0)
        self.assertFalse(any(r.memory for r in rows))
        d["reply_delay"][:] = DAY
        rows, counts = history(d)
        self.assertEqual(counts["rejected"], 1)
        self.assertEqual(counts["unique_confirmations"], 0)
        self.assertFalse(any(r.memory for r in rows))

    def test_member_delay_revoke_and_exception(self):
        d = events(8)
        d["member"][1] = 1
        d["exception"][3] = 1
        d["paused"][4] = 1
        d["revoked"][6] = 1
        rows, counts = history(d)
        self.assertEqual(
            [r.suggested for r in rows], [False, False, True, False, False, True, False, False]
        )
        self.assertEqual(
            [r.memory is not None for r in rows], [False, False, True, True, True, True, False, False]
        )
        self.assertEqual(counts["attempts"], 1)
        self.assertEqual(counts["commands"], 0)

    def test_original_decision_unchanged(self):
        d = events()
        d["reply_delay"][:] = 2 * DAY
        left, c = history(d)
        d["preference"][:] = 3
        right, c = history(d)
        self.assertEqual(left[:2], right[:2])
        self.assertNotEqual(left[2].memory, right[2].memory)
        self.assertFalse(left[2].suggested)  # due before the late answer
        self.assertTrue(left[3].suggested)
        self.assertFalse(right[3].suggested)
        d["reply_delay"][:] = 0
        instant, _ = history(d)
        self.assertIsNone(instant[0].memory)

    def test_unanswered_no_inference(self):
        d = events()
        d["responds"][:] = 0
        for arm in ("fixed", "active"):
            exposure, totals = history(d, arm)
            self.assertEqual(totals["silent"], 1)
            d["preference"][:] = 1
            self.assertEqual(history(d, arm)[0], exposure)
            self.assertFalse(any(e.memory for e in exposure))
            score, check, recommend = compare_policy(exposure)
            self.assertTrue(np.all(score == 0.5))
            self.assertFalse(check.any() or recommend.any())
        d["responds"][:] = 1
        d["reply_delay"][:] = 10 * DAY
        self.assertEqual(history(d)[1]["late_outside"], 1)

    def test_cap_per_home_no_oracle(self):
        d = events()
        second = deepcopy(d)
        second["home"][:] = 5
        second["preference"][:] = 0
        full = {k: np.concatenate([d[k], second[k]]) for k in d}
        # This input intentionally contains no labels, action, or outcome.
        rows, c = path(full, "val_time", "fixed", limit=2)
        self.assertEqual(c["attempts"], 2)
        self.assertEqual(rows[: len(d["home"])], history(d)[0])
        second["preference"][:] = 3
        full["preference"][len(d["home"]) :] = 3
        other, _ = path(full, "val_time", "fixed", limit=2)
        self.assertEqual(rows[:6], other[:6])
        self.assertNotEqual(rows[-1], other[-1])

    def test_policy_cannot_grant_or_revoke(self):
        d = events()
        exposure, _ = history(d)
        previous = deepcopy(exposure)
        for proposals in (np.zeros((6, 3)), np.ones((6, 3))):
            _, _, suggested = compare_policy(exposure, proposals)
            np.testing.assert_array_equal(suggested, [r.suggested for r in exposure])
            self.assertFalse(compare_policy(exposure, proposals, use_memory=False)[2].any())
            self.assertEqual(exposure, previous)
        self.assertEqual(hypothesize(3, 3, None, eligible=False).review, False)

    def test_empty_rating_loss(self):
        labels = np.full((30, 3), np.nan)
        labels[:20, 0] = 1
        model = fit(np.zeros((30, 5)), labels)
        self.assertEqual([r["observed"] for r in model], [20, 0, 0])
        self.assertEqual(model[1]["bias"], 0)
