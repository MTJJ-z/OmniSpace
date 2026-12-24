"""Individually matched questions. All fixtures are synthetic and local."""

from __future__ import annotations

import unittest

import numpy as np

from .asking.branches import STATES, branch, derive
from .asking.population import (
    CONTEXT,
    DEV,
    FOLLOW,
    FOLLOW_GATES,
    GATES,
    NEVER,
    REPLIES,
    REVIEW,
    SLOTS,
    TEST,
    TRAIN,
    WINDOW,
    Design,
    generate,
)


class Cohorts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = Design(1109, True)

    def test_person_time_and_family_split(self):
        seen = set()
        warm = None
        previous = 0
        for group in [TRAIN, DEV, TEST]:
            for part in group:
                spec = self.design.split(part)
                p, a = generate(spec)
                self.assertEqual(p.x.shape, (2 * spec.homes, 3, len(CONTEXT)))
                self.assertEqual(a.follow.shape, (2 * spec.homes, len(REVIEW)))
                self.assertEqual(len(set(zip(p.home, p.member, strict=True))), 2 * spec.homes)
                if part == "fit":
                    warm = p
                if part.endswith("_time"):
                    np.testing.assert_array_equal(warm.home, p.home)
                    self.assertFalse(np.array_equal(warm.x, p.x))
                else:
                    self.assertFalse(seen.intersection(p.home))
                    seen.update(p.home)
                self.assertGreater(spec.day, previous)
                self.assertFalse(
                    {"home", "member", "goal", "value", "lag", "delivery", "rating", "gate"}
                    & set(CONTEXT)
                )
                self.assertFalse(
                    {"follow", "unsafe", "rating", "revoke", "replace"} & p.arrays().keys()
                )
            previous = spec.day + FOLLOW // 24
        other = generate(Design(1259, True).split("fit"))[0]
        self.assertFalse(seen.intersection(other.home))

    def test_randomized_log_never_contains_an_alternate_reply(self):
        for part in TRAIN:
            p, a = generate(self.design.split(part))
            retained = p.randomized[:, None] == np.arange(len(SLOTS))
            self.assertTrue(np.all(retained.sum(axis=0) > 8))
            np.testing.assert_array_equal(retained, a.delivery >= 0)
            for name in ("lag", "reply", "complaint", "fault"):
                self.assertTrue(np.all(getattr(a, name)[~retained] == -1))
            with self.assertRaises(ValueError):
                branch(p, a, 0, (p.randomized[0] + 1) % 3)
            b = derive(p, a)
            np.testing.assert_array_equal(retained, b.short >= 0)

    def test_opt_out_unknown_and_missing_ratings(self):
        p, a = generate(self.design.split("dev_open"))
        self.assertTrue(set(range(len(GATES))).issubset(np.unique(p.gate)))
        self.assertTrue(np.all(a.delivery[p.gate != 0] == -1))
        self.assertTrue(np.all(a.complaint[a.delivery <= 0] == -1))
        self.assertTrue(np.all(a.complaint[a.fault > 0] == -1))
        self.assertTrue(
            np.all(a.ratings[(a.unsafe == 1) | (a.revoke <= FOLLOW) | (a.replace <= FOLLOW)] == -1)
        )
        i, j = np.argwhere(p.gate != 0)[0]
        with self.assertRaises(ValueError):
            branch(p, a, i, j)
        np.testing.assert_array_equal(derive(p, a).short >= 0, p.gate == 0)

    def test_reproducible_with_fresh_arrays(self):
        p, a = generate(self.design.split("dev_time"))
        same, again = generate(self.design.split("dev_time"))
        for x, y in ((p, same), (a, again)):
            for name, array in x.arrays().items():
                np.testing.assert_array_equal(array, y.arrays()[name])
                self.assertFalse(np.shares_memory(array, y.arrays()[name]))
        self.assertTrue(np.all(p.x[:, :, 0] >= 2))
        self.assertTrue(np.all(p.x[:, :, 0] >= p.x[:, :, 1] + p.x[:, :, 2]))
        self.assertTrue(np.array_equal(p.x[:, :, :4], np.repeat(a.follow[:, None, :4], 3, axis=1)))


class Attribution(unittest.TestCase):
    def setUp(self):
        self.p, self.a = generate(Design(1109, True).split("dev_new"))
        a = self.a
        a.unsafe[0] = 0
        a.revoke[0] = a.replace[0] = NEVER
        a.delivery[0] = 2
        a.reply[0] = REPLIES.index("remind10")
        a.lag[0] = 1
        a.fault[0] = 0

    def select(self, j=0):
        r, *out = branch(self.p, self.a, 0, j)
        return (STATES[r], *out)

    def test_late_is_indistinguishable_from_silence_until_release(self):
        self.a.lag[0] = -1
        self.a.reply[0] = 0
        silent = self.select()
        self.assertEqual(silent[1:], (0, 0, 0, 0))
        self.a.lag[0] = FOLLOW + 1
        self.a.reply[0] = 3
        self.assertEqual(self.select(), silent)
        self.a.lag[0] = WINDOW + 1
        self.assertEqual(self.select()[:2], silent[:2])
        self.assertEqual(self.select()[2:], (3, 3, 1))
        self.assertEqual(self.select(2)[2:], (0, 3, 1))
        self.a.lag[0] = WINDOW
        self.assertEqual(self.select(2), ("confirmed", 3, 0, 3, 1))

    def test_delivery_and_silence_are_observed_as_different_states(self):
        self.a.lag[0] = -1
        self.a.reply[0] = 0
        for i, label in enumerate(("failed", "unread", "silent")):
            self.a.delivery[0] = i
            self.assertEqual(self.select(), (label, 0, 0, 0, 0))

    def test_member_target_temporary_and_withdrawal(self):
        self.assertEqual(self.select(), ("confirmed", 3, 3, 3, 1))
        for i, reason in enumerate(("wrong_person", "other_object"), 1):
            self.a.fault[0] = i
            self.assertEqual(self.select(), (reason, 0, 0, 0, 0))
            self.a.reply[0] = 5
            self.assertEqual(self.select(), (reason, 0, 0, 0, 0))
            self.a.reply[0] = 3
        self.a.fault[0] = 0
        for k in (5, 6):
            self.a.reply[0] = k
            self.assertEqual(self.select(), (REPLIES[k], 0, 0, 0, 0))
        self.a.reply[0] = 3
        for cut, reason in ((self.a.revoke, "revoked"), (self.a.replace, "other_object")):
            cut[0] = 1
            self.assertEqual(self.select(), (reason, 0, 0, 0, 0))
            cut[0] = WINDOW
            self.assertEqual(self.select(), (reason, 0, 0, 0, 0))
            cut[0] = FOLLOW
            self.assertEqual(self.select(), ("confirmed", 3, 3, 0, 0))
            cut[0] = NEVER

    def test_only_scoped_reminder_can_produce_a_shadow(self):
        for gate in range(len(FOLLOW_GATES)):
            self.a.unsafe[0] = gate
            for k in range(1, 7):
                self.a.reply[0] = k
                self.assertEqual(self.select()[-1], int(gate == 0 and k == 3))

    def test_another_member_or_another_path_cannot_change_the_result(self):
        old = self.select()
        self.a.lag[1:] = -1
        self.a.reply[1:] = 0
        self.a.reply[0, 1:] = 4
        self.assertEqual(self.select(), old)
        self.assertEqual(self.select(1), ("confirmed", 4, 4, 4, 0))
        self.assertEqual(self.select(), old)
