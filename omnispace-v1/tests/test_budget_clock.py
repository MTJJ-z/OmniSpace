"""The question quota is a member setting with its own effective time."""

import json
import unittest

from omni import watching as w
from omni import week


class BudgetClock(unittest.TestCase):
    def setUp(self):
        self.s = w.new_state()
        self.go(week.ASK_DAY)

    def do(self, action, **data):
        w.act(self.s, action, data)

    def go(self, day, offset=0):
        self.do("seek", day=day, offset=offset)

    def test_future_disable_does_not_cancel_past_eligibility(self):
        before = w.replay_summary(self.s)
        self.go(10, 120)
        self.do("budget", limit=0)
        self.s = json.loads(json.dumps(self.s))
        self.go(10, 119)
        self.assertEqual(w.question_budget(self.s), 1)
        self.assertIsNone(w.preference_view(self.s)["budget_from"])
        self.go(week.ASK_DAY)
        self.assertEqual(w.replay_summary(self.s), before)
        self.assertEqual(before["advice"]["choice"], "clarify")
        self.go(10, 120)
        self.assertEqual(w.question_budget(self.s), 0)
        self.assertEqual(w.preference_view(self.s)["budget_from"], week.start(10) + 120)

    def test_same_instant_replaces_the_limit_not_the_question(self):
        self.do("budget", limit=0)
        with self.assertRaises(ValueError):
            self.do("ask")
        self.do("budget", limit=1)
        self.do("ask")
        self.do("budget", limit=0)
        self.do("budget", limit=1)
        self.assertEqual(len(self.s["budget_changes"]["U"]), 1)
        self.assertEqual(w.preference_view(self.s)["remaining"], 0)
        self.do("replace")
        self.assertEqual(w.preference_view(self.s)["remaining"], 0)
        self.assertFalse(w.preference_view(self.s)["questions"])
        with self.assertRaises(ValueError):
            self.do("ask")
        self.do("focus", member="V")
        self.assertEqual(w.preference_view(self.s)["remaining"], 1)
        self.assertIsNone(w.preference_view(self.s)["budget_from"])

    def test_effective_time_wins_over_insertion_order_and_visiting_identity(self):
        self.go(week.ASK_DAY, 100)
        self.do("budget", limit=1)
        self.go(week.ASK_DAY, 40)
        self.do("budget", limit=0)
        self.go(week.ASK_DAY, 120)
        self.assertEqual(w.question_budget(self.s), 1)
        self.assertEqual(w.advisory(self.s, 39, 4).choice, "clarify")
        self.assertEqual(w.advisory(self.s, 40, 4).choice, "quiet")
        self.assertEqual(w.advisory(self.s, 99, 4).choice, "quiet")
        self.assertEqual(w.advisory(self.s, 100, 4).choice, "clarify")
        self.do("focus", member="unknown")
        with self.assertRaises(ValueError):
            self.do("budget", limit=0)
        self.assertEqual(w.question_budget(self.s), 0)
        self.assertIsNone(w.preference_view(self.s)["budget_from"])

    def test_clear_all_dated_and_legacy_settings_for_only_one_member(self):
        self.s["budget"] = 0
        self.assertEqual(w.question_budget(self.s), 0)
        self.do("focus", member="V")
        self.assertEqual(w.question_budget(self.s), 1)
        self.s["budgets"] = {"V": 0}
        self.do("budget", limit=1)
        self.do("focus", member="U")
        self.do("budget", limit=1)
        self.go(8)
        self.do("budget", limit=0)
        self.go(0)
        self.do("forget")
        self.assertNotIn("U", self.s["budget_changes"])
        self.assertNotIn("budget", self.s)
        self.assertEqual(w.question_budget(self.s), 1)
        self.do("focus", member="V")
        self.assertEqual(w.question_budget(self.s), 0)
        self.go(8)
        self.assertEqual(w.question_budget(self.s), 1)
