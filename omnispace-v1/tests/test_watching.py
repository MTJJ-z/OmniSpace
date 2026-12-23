import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from omni import casebook, h07, watching, week
from omni.replay import Replay
from omni.store import Gone, Store


class SevenNights(unittest.TestCase):
    def setUp(self):
        self.s = watching.new_state()

    def send(self, action, **payload):
        watching.act(self.s, action, payload)

    def jump(self, day, t=0):
        self.send("seek", day=day, offset=t)
        return watching.view(self.s)

    def remember(self):
        self.jump(7)
        self.send("ask")
        self.jump(8)
        self.send("answer", id="Q1", value="remind10", save=True)

    def test_no_future_or_counterfactual_label(self):
        zero = self.jump(0)
        self.assertEqual(len(zero["diary"]["rows"]), 1)
        self.assertEqual(zero["diary"]["self"], 0)
        before = self.jump(0, 1799)
        self.assertEqual(before["observed"]["heating"], True)
        self.assertIsNone(before["actual"]["within"])
        after = self.jump(0, 1800)
        self.assertTrue(after["actual"]["within"])
        self.assertEqual(zero["opening"], before["opening"])
        self.assertEqual(before["opening"], after["opening"])
        self.assertFalse(after["observed"]["heating"])
        self.assertFalse(self.jump(1, 3000)["actual"]["within"])
        friday = self.jump(4)
        self.assertEqual(friday["actual"]["action"], "quiet")
        self.assertEqual(self.jump(4, 30)["actual"]["action"], "remind")
        self.assertEqual(self.jump(4, 60)["actual"]["action"], "request")
        self.assertFalse(self.jump(4, 90)["observed"]["heating"])
        sunday = self.jump(6, 7200)
        stats = sunday["diary"]
        self.assertEqual(
            [stats[k] for k in ("on", "n", "self", "timed", "within", "prompted")], [5, 7, 4, 3, 2, 1]
        )
        self.assertIsNone(stats["rows"][6]["within"])
        self.assertEqual(self.jump(0), zero)

    def test_censor_changes_and_reconstruction(self):
        left = self.jump(0, 700)
        self.jump(0, 1200)
        self.send("edit", occupied="on", heating="conflict")
        edited = self.jump(0, 1800)
        self.assertIsNone(edited["observed"]["heating"])
        self.assertEqual(edited["facts"]["heating"]["validity"], "conflict")
        self.assertFalse(edited["actual"]["self"])
        self.assertEqual(self.jump(0, 700), left)
        with self.assertRaises(ValueError):
            self.send("edit", heating="on")
        self.send("restore")
        self.assertTrue(self.jump(0, 1800)["actual"]["self"])

    def test_only_current_day_exception(self):
        self.remember()
        self.jump(9, 100)
        self.send("cancel")
        self.assertFalse(self.jump(9, 240)["recommendations"])
        self.assertEqual(self.jump(10)["advice"]["due"], week.start(10) + 480)
        self.assertEqual(len(self.jump(10, 480)["recommendations"]), 1)

    def test_no_duplicate_shadow_on_rewind(self):
        self.remember()
        self.assertEqual(self.jump(7)["memory"]["preference"], None)
        self.assertEqual(self.jump(9)["advice"]["choice"], "wait")
        self.assertEqual(self.jump(9)["advice"]["due"], week.start(9) + 240)
        self.assertEqual(self.jump(9, 239)["recommendations"], [])
        for t in (1200, 240, 360, 240, 500, 7200):
            reminders = self.jump(9, t)["recommendations"]
            self.assertEqual(len(reminders), 1)
            self.assertEqual(reminders[0]["at"], week.start(9) + 240)
        self.assertEqual(self.jump(9, 0)["recommendations"], [])

    def test_due_time_recheck_no_backfill(self):
        for change in (
            {"heating": "off"},
            {"heating": "missing"},
            {"heating": "conflict"},
            {"occupied": "stale"},
            {"occupied": "on"},
            {"water": "on"},
            {"drying": "on"},
            {"paused": True},
            {"end_age": None},
        ):
            with self.subTest(change=change):
                self.setUp()
                self.remember()
                self.jump(9, 180)
                self.send("edit", **change)
                self.assertFalse(self.jump(9, 240)["recommendations"])
                self.jump(9, 300)
                self.send(
                    "edit",
                    heating="on",
                    occupied="off",
                    water="off",
                    drying="off",
                    end_age=6,
                    paused=False,
                )
                self.assertFalse(self.jump(9, 900)["recommendations"])

    def test_ask_budget_and_delayed_answer(self):
        self.jump(7)
        self.send("budget", limit=0)
        with self.assertRaises(ValueError):
            self.send("ask")
        self.send("budget", limit=1)
        self.send("ask")
        with self.assertRaises(ValueError):
            self.send("ask")
        self.assertIsNone(self.jump(7, 7200)["memory"]["preference"])
        self.send("focus", member="V")
        self.assertFalse(self.jump(8)["memory"]["questions"])
        with self.assertRaises(ValueError):
            self.send("answer", id="Q1", value="remind10", save=True)
        self.send("focus", member="U")
        self.send("answer", id="Q1", value="keep15", save=False)
        self.assertFalse(self.jump(9)["memory"]["preference"])
        self.assertFalse(self.jump(9)["settings"]["exception"])

    def test_revocation_replacement_and_purge(self):
        self.remember()
        self.jump(9)
        self.send("focus", member="V")
        self.assertIsNone(self.jump(9)["memory"]["preference"])
        self.assertEqual(self.jump(9)["history"]["n"], 0)
        self.send("save", value="quiet", explicit=True)
        self.send("focus", member="U")
        self.send("bookmark")
        self.send("revoke")
        self.assertFalse(self.jump(9, 500)["recommendations"])
        self.send("forget")
        self.assertFalse(self.jump(8)["memory"]["questions"])
        self.assertFalse(self.jump(9)["saved"])
        self.send("focus", member="V")
        self.assertEqual(self.jump(9)["memory"]["preference"]["value"], "quiet")
        self.send("replace")
        self.assertIsNone(self.jump(9)["memory"]["preference"])
        self.assertEqual(self.jump(9)["history"]["n"], 0)

    def test_member_specific_exceptions_and_shared_measurements(self):
        self.jump(9)
        self.send("request")
        self.send("budget", limit=0)
        self.send("edit", exception=True, water="on")
        u = self.jump(9)
        self.assertTrue(u["settings"]["exception"])
        self.assertIsNotNone(u["control"]["request"])
        self.send("focus", member="V")
        v = self.jump(9)
        self.assertTrue(v["observed"]["water"])
        self.assertFalse(v["settings"]["exception"])
        self.assertIsNone(v["control"]["request"])
        self.assertEqual(v["memory"]["budget"], 1)
        self.assertNotIn("当次不打扰", str(v["events"]))
        self.send("focus", member="unknown")
        with self.assertRaises(ValueError):
            self.send("budget", limit=1)
        self.send("focus", member="U")
        self.send("forget")
        erased = self.jump(9)
        self.assertTrue(erased["observed"]["water"])
        self.assertFalse(erased["settings"]["exception"])
        self.assertIsNone(erased["control"]["request"])
        self.assertEqual(erased["memory"]["budget"], 1)

    def test_direct_save_supersedes_open_question(self):
        self.jump(7)
        self.send("ask")
        self.jump(8)
        self.send("save", value="quiet", explicit=True)
        self.assertFalse(self.jump(8)["memory"]["questions"][0]["open"])
        self.assertTrue(self.jump(7)["memory"]["questions"][0]["open"])
        self.jump(8)
        with self.assertRaises(ValueError):
            self.send("answer", id="Q1", value="remind10", save=True)

    def test_separate_request_does_not_execute(self):
        self.assertNotIn("heat_only", self.jump(0)["branches"])
        self.send("request")
        self.assertIn("heat_only", self.jump(0, 59)["forecast"]["future"])
        self.assertNotIn("heat_only", self.jump(0, 60)["branches"])
        self.send("edit", shared=True)
        self.send("request")
        self.assertNotIn("heat_only", self.jump(0, 65)["branches"])
        self.send("edit", shared=False)
        self.assertNotIn("heat_only", self.jump(0, 65)["branches"])
        self.send("request")
        self.send("replace")
        self.assertNotIn("heat_only", self.jump(0, 66)["branches"])
        self.assertEqual(self.jump(0, 66)["control"]["commands"], 0)

    def test_failure_does_not_block_control_or_mutate_facts(self):
        self.remember()
        v = self.jump(9, 120)
        self.send("options", fail=True)
        w = self.jump(9, 120)
        self.assertFalse(w["forecast"]["available"])
        self.assertEqual(w["facts"], v["facts"])
        self.assertEqual(w["advice"], v["advice"])
        self.send("options", fail=False, model="object_gate", edges=[1])
        self.assertEqual(self.jump(9, 120)["forecast"]["gates"][1], 0)
        self.assertEqual(self.jump(9, 120)["facts"], v["facts"])
        self.send("cancel")
        self.assertFalse(self.jump(9, 250)["recommendations"])


class LocalBoundary(unittest.TestCase):
    def test_case_visibility(self):
        def take(k, i):
            return casebook.inspect(k, i)["decisions"]

        self.assertEqual(len(take("helpful", 0)), 1)
        a, b = take("helpful", 3)
        self.assertEqual(a["labels"]["720"]["reason"], "intervention")
        self.assertEqual(b["branch"], "unanswered")
        self.assertIsNone(b["reward"])
        self.assertEqual(take("bothered", 3), [a, b])
        for case, reward in (("helpful", 1), ("bothered", -1), ("unanswered", None), ("revoked", None)):
            earlier, later = take(case, 5)
            self.assertEqual(later["projection"], b["projection"])
            self.assertIsNone(earlier["reward"])
            self.assertEqual(later["reward"], reward)
            self.assertNotIn("switch.bath_heat", later["masked_sources"])
            self.assertNotIn("sensor.independent", later["masked_sources"])

    def test_features_need_state_consent(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.db"
            grant = h07.build(path)
            with Replay(path, grant.id, "replay", lambda: h07.START + 600) as log:
                with self.assertRaises(PermissionError):
                    log.before("D2", h07.START + 600)
            with Replay(path, grant.id, "state", lambda: h07.START + 600) as log:
                with self.assertRaises(ValueError):
                    log.before("D2", h07.START + 600, -1)
                snap = log.before("D2", h07.START + 600, 60)
                self.assertEqual(snap.at, h07.START + 240)
                self.assertTrue(all(s.visible(snap.at) for s in snap.samples))

    def test_replay_state_session_only(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.db"
            store = Store(path)
            a, b = store.create(), store.create()
            before = store.export(a)["state"]["bedroom"]
            store.perform(a, "replay", 0, "save", {"value": "quiet", "explicit": True})
            store = Store(path)
            self.assertIsNotNone(store.read(a, "replay")["memory"]["preference"])
            self.assertIsNone(store.read(b, "replay")["memory"]["preference"])
            self.assertEqual(store.export(a)["state"]["bedroom"], before)
            store.perform(a, "replay", 1, "wipe", {})
            with self.assertRaises(Gone):
                store.read(a, "replay")
            self.assertNotIn(b"remind10", path.read_bytes())
