"""Only the active synthetic identity's observations are downloadable at a cut."""

from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from omni import replay_record, watching, week
from omni.store import KEEP_SECONDS, Gone, StaleRequest, Store


class Scope(unittest.TestCase):
    def setUp(self):
        self.s = watching.new_state()
        self.go(7)
        self.do("ask")
        self.pending = self.report()
        self.go(8)
        self.do("answer", id="Q1", value="remind10", save=True)
        self.go(9, 60)
        self.do("request")
        self.do("bookmark")
        self.do("edit", exception=True, water="on")

    def do(self, action, **payload):
        watching.act(self.s, action, payload)

    def go(self, day, offset=0):
        self.do("seek", day=day, offset=offset)

    def report(self):
        return replay_record.project(self.s)

    def test_visible_only_from_answer_and_causal_rewind(self):
        record = self.report()
        self.assertEqual(record["memory"]["preference"]["origin"], "Q1")
        q = record["memory"]["questions"][0]
        self.assertEqual(q["reply"], dict(at=week.start(8), delay_seconds=86400, confirmed=True))
        self.assertEqual(record["requests"][0]["at"], week.start(9) + 60)
        self.assertEqual(record["edits"][-1]["change"], {"exception": True})
        self.assertEqual(len(record["cuts"]), 1)
        self.assertEqual(record["cuts"][0]["advice"]["choice"], "wait")
        self.assertEqual(len(record["checks"]), 1)
        self.assertNotIn("checks", record["cuts"][0])
        for field in ("_path", "last_edit", "seq", "editable", "return-", "answer_at"):
            self.assertNotIn(field, json.dumps(record))
        self.go(10)
        self.do("budget", limit=0)
        self.do("revoke")
        self.do("replace")
        self.go(7)
        self.assertEqual(self.report(), self.pending)
        self.assertNotIn("reply", self.report()["memory"]["questions"][0])
        self.go(0)
        self.assertEqual(self.report(), replay_record.project(watching.new_state()))

    def test_switching_members_hides_personal_edits_and_preserves_shared_reads(self):
        for who in ("V", "unknown"):
            self.do("focus", member=who)
            report = self.report()
            self.assertEqual(report["edits"], [dict(change={"water": "on"}, time=60, day=9, version=1)])
            self.assertTrue(report["observed"]["water"])
            self.assertFalse(report["requests"] or report["cuts"] or report["checks"])
            for fragment in ('"U"', "remind10", "Q1", "exception", "return-"):
                self.assertNotIn(fragment, json.dumps(report))
            self.assertEqual(report["memory"] is None, who == "unknown")
            if who == "unknown":
                self.do("bookmark")
                self.assertFalse(self.report()["cuts"])
                self.assertIsNone(self.report()["advice"])
        self.do("focus", member="U")
        self.assertEqual(len(self.report()["cuts"]), 1)

    def test_purge_and_revoke_are_distinct(self):
        self.do("revoke")
        r = self.report()
        self.assertIsNone(r["memory"]["preference"])
        self.assertEqual(r["memory"]["actions"][-1]["action"], "revoke")
        self.assertNotIn("remind10", json.dumps(r))
        self.do("focus", member="V")
        self.do("save", value="quiet", explicit=True)
        self.do("focus", member="U")
        self.do("forget")
        self.go(7)
        self.assertEqual(self.report()["memory"]["questions"], [])
        self.go(9, 100)
        x = self.report()
        self.assertEqual(x["memory"]["actions"], [])
        self.assertFalse(x["cuts"] or x["requests"])
        self.assertTrue(x["observed"]["water"])
        self.do("focus", member="V")
        self.assertEqual(self.report()["memory"]["preference"]["value"], "quiet")

    def test_replacement_scopes_questions_and_old_cuts(self):
        self.go(9, 180)
        self.do("replace")
        later = self.report()
        self.assertEqual(later["version"], 2)
        self.assertIsNone(later["memory"]["preference"])
        self.assertEqual(later["memory"]["questions"], [])
        self.assertFalse(later["requests"] or later["edits"] or later["cuts"])
        self.assertEqual(later["replacements"][0]["time"], 180)
        self.assertIsNone(later["observed"]["heating"])
        self.assertTrue(later["observed"]["water"])
        self.go(9, 179)
        old = self.report()
        self.assertFalse(old["replacements"])
        self.assertEqual(old["version"], 1)
        self.assertEqual(len(old["requests"]), 1)
        self.assertEqual(len(old["cuts"]), 1)

    def test_frozen_forecasts_keep_future_scores_out_of_estimate(self):
        self.go(0)
        self.do("bookmark")
        first = self.report()
        self.assertNotIn("actual", first["checks"][0]["self30m"])
        self.go(0, 1800)
        verified = self.report()
        self.assertTrue(verified["checks"][0]["self30m"]["actual"])
        self.assertEqual(verified["cuts"], first["cuts"])
        self.go(0)
        self.assertEqual(first, self.report())
        self.assertEqual((first["control"]["sent"], first["control"]["commands"]), (0, 0))
        before = deepcopy(self.s)
        first["cuts"][0]["forecast"]["future"].clear()
        first["edits"].clear()
        self.assertEqual(self.s, before)


class Download(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = Mock(return_value=1700000000)
        self.storage = Store(Path(tmp.name) / "home.db", self.now)
        self.key = self.storage.create()
        self.rev = 0

    def do(self, screen, action, **data):
        x = self.storage.perform(self.key, screen, self.rev, action, data)
        self.rev = x["revision"]
        return x

    def test_export_is_read_only_isolated_and_checked_in_one_implicit_read_transaction(self):
        self.do("bedroom", "configure", permission="confirm")
        waiting = self.do("bedroom", "start", autoplay=True)
        self.do("replay", "bookmark")
        self.now.return_value += 120
        with (
            patch.object(
                self.storage, "transaction", side_effect=AssertionError("no writable database")
            ),
            patch.object(self.storage, "_tick", side_effect=AssertionError("no clock")),
        ):
            result = self.storage.export(self.key, screen="replay", revision=self.rev)
            self.assertEqual(set(result["state"]), {"replay"})
            self.assertEqual(result["format"], "omnispace-local/v2")
            self.assertNotIn(waiting["task"]["id"], json.dumps(result))
            with patch.object(replay_record, "project", side_effect=AssertionError("no replay data")):
                bed = self.storage.export(self.key, screen="bedroom", revision=self.rev)
            self.assertEqual(set(bed["state"]), {"bedroom"})
            self.assertEqual(bed["state"]["bedroom"]["task"]["phase"], "confirm")
        self.storage.tick()
        self.assertEqual(self.storage.read(self.key)["task"]["phase"], "expired")
        self.assertEqual(self.rev, self.storage.read(self.key)["revision"])

    def test_old_member_cannot_download_after_focus_changes(self):
        last = self.do("replay", "save", value="remind10", explicit=True)
        self.do("replay", "focus", member="V")
        with self.assertRaises(StaleRequest):
            self.storage.export(self.key, screen="replay", revision=last["revision"])
        view = self.storage.export(self.key, screen="replay", revision=self.rev)
        self.assertNotIn("remind10", json.dumps(view))
        self.assertEqual(view["state"]["replay"]["member"], "V")
        self.now.return_value += KEEP_SECONDS
        with self.assertRaises(Gone):
            self.storage.export(self.key, screen="replay", revision=self.rev)
