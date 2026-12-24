"""A virtual what-if may depend only on its own visible state and the same episode."""

import json
import unittest

from omni import watching, week


class RequestClock(unittest.TestCase):
    def setUp(self):
        self.s = watching.new_state()

    def op(self, action, **payload):
        watching.act(self.s, action, payload)

    def go(self, t, day=0):
        self.op("seek", day=day, offset=t)

    def review(self):
        config, _, seen = watching.observed(self.s, self.s["now"])
        data = watching.compare_paths(self.s, config, seen)
        self.assertEqual((data["commands"], data["sent"]), (0, 0))
        return data

    def test_edit_in_the_future_is_neither_visible_nor_preapproved(self):
        self.go(500)
        self.op("request")
        ordinary = self.review()
        self.setUp()
        self.go(519)
        self.op("edit", vent="off")
        self.go(500)
        self.op("request")
        self.assertEqual(self.review(), ordinary)
        self.go(518)
        self.assertIn("heat_only", self.review()["allowed"])
        self.go(519)
        self.assertNotIn("heat_only", self.review()["allowed"])
        self.assertIn("现场", "".join(self.review()["blocked"]))

    def test_request_is_ordered_by_its_clock_not_insertion(self):
        self.go(570)
        self.op("request")
        self.go(500)
        self.op("request")
        self.go(570)
        self.assertEqual(self.review()["request"]["offset"], 570)
        self.assertIn("heat_only", self.review()["allowed"])
        self.go(630)
        self.assertNotIn("heat_only", self.review()["allowed"])

    def test_same_second_fresh_request_and_json_restart(self):
        self.op("request")
        self.op("edit", vent="off")
        self.op("edit", vent="on")
        self.assertNotIn("heat_only", self.review()["allowed"])
        self.op("request")
        self.s = json.loads(json.dumps(self.s))
        self.go(59)
        self.assertIn("heat_only", self.review()["allowed"])
        self.go(60)
        self.assertNotIn("heat_only", self.review()["allowed"])

    def test_other_person_cannot_revive_old_wiring_by_removing_a_shared_edit(self):
        self.op("edit", shared=False)
        self.op("request")
        self.op("focus", member="V")
        self.op("restore")
        self.op("edit", shared=True)
        self.op("restore")
        self.op("edit", shared=False)
        self.op("focus", member="U")
        self.assertNotIn("heat_only", self.review()["allowed"])

    def test_contact_and_decision_are_new_events_even_with_same_readings(self):
        self.go(week.FRIDAY_ASK - 1, day=4)
        self.op("request")
        self.go(week.FRIDAY_ASK, day=4)
        self.assertNotIn("heat_only", self.review()["allowed"])
        self.op("request")
        self.assertIn("heat_only", self.review()["allowed"])
        self.go(week.FRIDAY_REPLY, day=4)
        self.assertNotIn("heat_only", self.review()["allowed"])

    def test_personal_edits_and_request_pressure_do_not_change_other_scope(self):
        self.op("request")
        first = self.review()
        self.op("focus", member="V")
        self.op("cancel")
        for t in range(15):
            self.go(t)
            self.op("request")
        self.assertNotIn("heat_only", self.review()["allowed"])
        self.op("focus", member="U")
        self.assertEqual(self.review(), first)
        self.op("focus", member="V")
        self.op("forget")
        self.op("focus", member="U")
        self.assertEqual(self.review(), first)

    def test_legacy_save_lacking_a_witness_is_inspectable_but_ineligible(self):
        self.s["requests"].append(watching.cursor(self.s) | dict(index=0))
        self.assertIsNotNone(self.review()["request"])
        self.assertNotIn("heat_only", self.review()["allowed"])
        self.op("request")
        self.assertIn("heat_only", self.review()["allowed"])
