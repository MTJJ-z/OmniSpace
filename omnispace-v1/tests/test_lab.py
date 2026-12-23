import json
import unittest
from copy import deepcopy

from omni import lab
from tools.freeze_lab import verify_capture


class CursorTests(unittest.TestCase):
    def setUp(self):
        self.page = lab.overview()

    def test_every_visible_prefix(self):
        capture = lab._fixture()["capture"]
        verify_capture(capture)
        self.assertEqual(self.page["totals"]["events"], self.page["totals"]["discarded"])
        self.assertNotIn("scenarios", self.page["collector"])
        for name, size in self.page["steps"].items():
            whole = lab.inspect(name, size - 1)
            for i in range(size):
                partial = lab.inspect(name, i)
                self.assertEqual(partial["rows"], whole["rows"][: i + 1])
                at = partial["rows"][-1]["at"]
                self.assertTrue(all(cmd["time"] <= at for cmd in partial["commands"]))
                events = [e for point in partial["rows"] for e in point["events"]]
                self.assertEqual(len(events), partial["count"])
                self.assertTrue(all(e["available"] <= at for e in events))
                if i == 0:
                    self.assertEqual(partial["count"], 3)
                    self.assertEqual(partial["commands"], [])
            with self.assertRaises(ValueError):
                lab.inspect(name, size)
        with self.assertRaises(ValueError):
            lab.inspect("dry", -1)

    def test_command_never_confirms_itself(self):
        for name in lab.SCENARIOS:
            seq = lab.inspect(name, self.page["steps"][name] - 1)["rows"]
            for point in seq:
                if point["command"]:
                    self.assertIsNone(point["reply"])
            final = seq[-1]
            if name in ("dry", "delay"):
                self.assertEqual(final["reply"]["state"], "off")
                first = next(p for p in seq if p["reply"])
                self.assertEqual(first["reply"]["state"], "on")
                if name == "delay":
                    cmd = next(p for p in seq if p["command"])
                    self.assertGreaterEqual(first["at"] - cmd["at"], 5)
            else:
                self.assertIsNone(final["reply"])
            if name == "silent":
                self.assertIs(final["readings"]["switch.air_mist"]["value"], False)
                self.assertFalse(final["events"])
            if name == "missing":
                self.assertIsNone(final["readings"]["sensor.air_humidity"]["value"])
            if name == "offline":
                self.assertIsNone(final["readings"]["switch.air_mist"]["value"])

    def test_no_user_or_login_data(self):
        text = lab.DATA.read_text()
        self.assertIn("system-read-only", text)
        for key in (
            "user_id",
            "context_id",
            "access_token",
            "friendly_name",
            "password",
            "file://",
            "/workspace/",
        ):
            self.assertNotIn(key, text)
        self.assertEqual(len(self.page["table"]["rows"]), 8)
        self.assertEqual(self.page["table"]["commands"], 4)
        self.assertEqual(self.page["table"]["sha256"], self.page["table"]["final_sha256"])
        self.assertNotIn("ha_snapshot", json.dumps(self.page))

    def test_future_sample_or_incorrect_cursor_rejected(self):
        for kind in ("future", "bad_role", "wrong_channel", "dupes"):
            trial = deepcopy(lab._fixture()["capture"])
            dry = trial["scenarios"]["dry"]
            if kind == "future":
                dry["events"][2]["available"] += 120
            elif kind == "bad_role":
                trial["collector_role"] = "system-users"
            elif kind == "wrong_channel":
                dry["cuts"][0]["readings"]["switch.air_mist"]["event"] = dry["events"][-1]["event"]
            else:
                dry["events"][0]["event"] = dry["events"][1]["event"]
            with self.assertRaises(AssertionError):
                verify_capture(trial)
