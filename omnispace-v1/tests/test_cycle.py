"""A separate synthetic night with two distinct heating intervals."""

import unittest

from omni import watching, week


class ControlNight(unittest.TestCase):
    def setUp(self):
        self.s = watching.new_state()

    def seek(self, at):
        watching.act(self.s, "seek", dict(day=week.CONTROL_DAY, offset=at))
        return watching.view(self.s)

    def test_realized_changes_cannot_be_recovered_before_their_cut(self):
        before = self.seek(0)
        self.assertEqual([x["kind"] for x in before["events"]], ["play"])
        self.assertNotIn("reopen", {e["kind"] for e in self.seek(2399)["events"]})
        self.assertNotIn("timer", {e["kind"] for e in self.seek(3599)["events"]})
        more = self.seek(7200)
        self.assertEqual([x["kind"] for x in more["events"]], ["play", "self", "reopen", "timer"])
        self.assertEqual(before["opening"], more["opening"])
        self.assertEqual(before["diary"], more["diary"])
        self.assertEqual(self.seek(0), before)

    def test_modes_and_independent_meter_update_on_event_boundary(self):
        for at, state in [
            (1799, True),
            (1800, False),
            (2399, False),
            (2400, True),
            (3599, True),
            (3600, False),
            (7200, False),
        ]:
            data = self.seek(at)
            self.assertIs(data["observed"]["heating"], state)
            self.assertEqual(data["facts"]["meter"]["value"], 1170 if state else 14)
            self.assertEqual(data["control"]["commands"], 0)

    def test_sleep_note_is_not_a_timestamped_mode_or_power_report(self):
        for day in (6, week.ASK_DAY):
            watching.act(self.s, "seek", dict(day=day, offset=week.SPAN))
            observed = watching.view(self.s)
            self.assertTrue(observed["actual"]["self"])
            self.assertIsNone(observed["actual"]["timed"])
            self.assertIsNone(observed["actual"]["within"])
            for key in ("heating", "meter"):
                self.assertEqual(observed["facts"][key]["validity"], "missing")
                self.assertIsNone(observed["facts"][key]["value"])

    def test_fork_censors_second_period_without_changing_first_stop(self):
        self.seek(1900)
        watching.act(self.s, "edit", dict(occupied="on"))
        later = self.seek(2600)
        self.assertEqual([x["kind"] for x in later["events"]], ["play", "self", "edit"])
        self.assertIs(later["observed"]["heating"], False)
        self.assertTrue(later["actual"]["within"])
        watching.act(self.s, "restore", {})
        self.assertTrue(self.seek(2600)["observed"]["heating"])
