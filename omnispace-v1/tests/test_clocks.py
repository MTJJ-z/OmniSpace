"""Wall-clock retention and per-task virtual time have distinct contracts."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from omni.store import KEEP_SECONDS, Gone, Store


class ClockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.clock = Mock(return_value=1700000000.0)
        self.epoch = self.clock()
        self.svc = Store(Path(temp.name) / "demo.db", self.clock)
        self.key = self.svc.create()
        self.rev = 0
        self.act("configure", permission="confirm")
        start = self.act("start", autoplay=True)
        self.start = start["now"]
        self.tid = start["task"]["id"]

    def act(self, action, **kw):
        data = self.svc.perform(self.key, "bedroom", self.rev, action, kw)
        self.rev = data["revision"]
        return data

    def persisted(self):
        with self.svc.transaction() as db:
            row = db.execute("SELECT data FROM sessions WHERE key=?", (self.key,)).fetchone()
        return json.loads(row["data"])["bedroom"] if row else None

    def test_half_second_retriggers_cannot_postpone_expiry(self):
        for i in range(1, 126):
            self.clock.return_value = self.epoch + i / 2
            self.svc.tick()
            last = self.act("start", autoplay=True)
        self.assertEqual(last["now"] - self.start, 60)
        self.assertEqual(last["task"]["phase"], "expired")
        with self.assertRaises(ValueError):
            self.act("confirm", task=self.tid, member="U")
        self.assertEqual(self.persisted()["lock"]["sent"], [])

    def test_other_view_writes_and_polls_cannot_steal_partial_ticks(self):
        for i in range(1, 5):
            self.clock.return_value = self.epoch + i * 0.25
            self.svc.read(self.key)
            self.svc.export(self.key)
            self.rev = self.svc.perform(self.key, "replay", self.rev, "budget", {"limit": i % 2})[
                "revision"
            ]
        current = self.svc.read(self.key)
        self.assertEqual(current["now"] - self.start, 1)
        self.assertEqual(set(self.svc.export(self.key)["state"]), {"bedroom", "replay"})

    def test_rate_changes_and_explicit_pause_keep_fraction(self):
        self.clock.return_value = self.epoch + 0.4
        self.act("speed", task=self.tid, value=0)
        self.clock.return_value = self.epoch + 20.4
        self.assertEqual(self.svc.read(self.key)["now"], self.start)
        self.act("speed", task=self.tid, value=5)
        self.clock.return_value += 0.1
        self.act("speed", task=self.tid, value=1)
        self.clock.return_value = self.epoch + 20.6
        self.assertEqual(self.svc.read(self.key)["now"] - self.start, 1)
        self.clock.return_value = self.epoch + 79.599
        ok = self.act("confirm", task=self.tid, member="U")
        self.assertEqual(ok["task"]["phase"], "tracking")
        self.assertEqual(ok["now"] - self.start, 59)

    def test_expired_and_invalid_confirm_keeps_terminal_state_without_poll(self):
        self.clock.return_value = self.epoch + 60
        with self.assertRaises(ValueError):
            self.act("confirm", task=self.tid, member="U")
        data = self.persisted()
        self.assertEqual(data["task"]["phase"], "expired")
        self.assertEqual(data["lock"]["sent"], [])
        self.assertEqual(data["speed"], 0)
        self.assertEqual(self.svc.read(self.key)["revision"], self.rev)

    def test_rate_remainder_cannot_spill_into_new_episode(self):
        self.clock.return_value += 0.95
        self.act("cancel", task=self.tid)
        self.act("next", task=self.tid)
        episode = self.act("start", autoplay=True)
        self.clock.return_value += 0.2
        self.assertEqual(self.svc.read(self.key)["now"], episode["now"])

    def test_partial_action_failure_does_not_commit_manual_step(self):
        self.clock.return_value += 1.5
        with self.assertRaises(ValueError):
            self.act("meter", task=self.tid, value=False)
        self.assertEqual(self.persisted()["now"] - self.start, 1)
        self.assertEqual(self.svc.read(self.key)["now"] - self.start, 1)
        self.clock.return_value += 0.5
        self.assertEqual(self.svc.read(self.key)["now"] - self.start, 2)

    def test_expired_rows_not_recoverable_between_periodic_cleanups(self):
        self.clock.return_value = self.epoch + KEEP_SECONDS - 1
        self.svc.tick()
        self.svc.read(self.key)
        self.clock.return_value += 1
        with self.assertRaises(Gone):
            self.act("next", task=self.tid)
        self.assertIsNone(self.persisted())
        with self.assertRaises(Gone):
            self.svc.export(self.key)
        with self.assertRaises(Gone):
            self.svc.read(self.key)

    def test_tick_purges_at_retention_boundary_even_when_inactive(self):
        self.act("cancel", task=self.tid)
        self.clock.return_value = self.epoch + KEEP_SECONDS - 1
        self.svc.tick()
        self.assertIsNotNone(self.persisted())
        self.clock.return_value += 1
        self.svc.tick()
        self.assertIsNone(self.persisted())

    def test_civil_clock_step_back_does_not_extend_a_live_grant(self):
        monotonic = Mock(return_value=100.0)
        server = Store(self.svc.path, self.clock, timer=monotonic)
        key = server.create()
        server.perform(key, "bedroom", 0, "configure", {"permission": "confirm"})
        first = server.perform(key, "bedroom", 1, "start", {"autoplay": True})
        self.clock.return_value -= 3600
        monotonic.return_value += 60
        data = server.read(key)
        self.assertEqual(data["task"]["phase"], "expired")
        self.assertEqual(data["now"] - first["now"], 60)
        self.assertIsNone(data["task"]["command"])

    def test_restart_discards_elapsed_fraction_and_never_reactivates(self):
        self.clock.return_value += 0.75
        self.act("speed", task=self.tid, value=1)
        rebooted = Store(self.svc.path, self.clock)
        self.assertEqual(rebooted.read(self.key)["task"]["phase"], "interrupted")
        self.assertEqual(set(rebooted.export(self.key)["state"]), {"bedroom"})
        self.svc = rebooted
        self.rev = rebooted.read(self.key)["revision"]
        self.act("next", task=self.tid)
        follow = self.act("start", autoplay=True)
        self.clock.return_value += 0.5
        self.assertEqual(self.svc.read(self.key)["now"], follow["now"])
