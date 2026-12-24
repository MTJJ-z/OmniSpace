"""The test harness may expose only sanitized state changes of the active room."""

import json
import unittest
from dataclasses import replace

from omni.h07 import START
from omni.ha_stream import NeedResync
from omni.world import BATH
from tests.test_capture import HEAT, MEDIA, Harness
from tools.entity_feed import StateFeed


class Wire:
    def __init__(self, *events):
        self.events = list(events)
        self.seq = 42
        self.calls = []
        self.ws = self

    def call(self, cmd, **kw):
        self.calls.append((cmd, kw))

    def recv(self):
        return json.dumps(dict(type="event", id=self.seq, event=self.events.pop(0)))


def first(value="off", at=START):
    return {
        "a": {
            HEAT: {"lc": at, "s": value, "a": {"friendly_name": "secret"}},
            MEDIA: {"lc": at, "s": "secret", "c": "secret"},
        }
    }


def change(t, value="on"):
    return {"c": {HEAT: {"+": {"s": value, "lc": t}}}}


class LiveFeed(Harness):
    def writer(self):
        w = self.collect(
            replace(
                self.grant,
                origin="isolated_ha",
                rooms=(BATH,),
                purposes=("replay",),
                channels=((HEAT, "state"), (MEDIA, "state")),
            )
        )
        w.bind(self.g, START)
        self.now += 2
        return w

    def test_projection_does_not_echo_unsupported_text(self):
        w = self.writer()
        client = Wire(first("secret"), change(START + 0.1))
        feed = StateFeed(client, w, lambda _: None)
        self.assertEqual(client.calls, [("subscribe_entities", {"entity_ids": [HEAT]})])
        self.assertEqual(feed.read(), {HEAT: "invalid"})
        self.assertEqual(feed.read(), {HEAT: "on"})
        self.assertNotIn("secret", json.dumps(feed.readout))
        self.assertNotIn(b"secret", self.db.read_bytes())
        self.assertEqual(feed.filtered, 1)
        self.assertIsNone(feed.readout[0]["observed"])

    def test_wire_retry_does_not_consume_a_second_sample(self):
        w = self.writer()
        item = change(START + 0.5)
        client = Wire(first(), item, item, change(START + 0.6, "off"))
        feed = StateFeed(client, w, lambda e: e.changed)
        self.assertEqual(feed.read()[HEAT], "off")
        self.assertEqual(feed.read()[HEAT], "on")
        self.assertEqual(feed.read()[HEAT], "off")
        self.assertEqual(len(self.read().evidence(self.now)), 3)
        self.assertEqual(len(feed.readout), 3)
        self.assertEqual(feed.repeated, 1)
        self.assertEqual(feed.discarded, 3)

    def test_unchanged_address_and_boolean_do_not_authorize_another_domain_class(self):
        w = self.writer()
        raw = first()
        raw["a"][HEAT]["a"]["device_class"] = "occupancy"
        client = Wire(raw, change(START + 1.1))
        stream = StateFeed(client, w, lambda e: e.changed)
        with self.assertRaises(NeedResync):
            stream.read()
        self.assertTrue(stream.reader.stopped)
        self.assertEqual(len(client.events), 1)
        self.assertEqual(self.read().evidence(self.now), [])
        self.assertEqual(len(self.read().live(self.now).gaps), 1)

    def test_terminal_gap_and_recovery_drop_old_baseline(self):
        w = self.writer()
        client = Wire(first(), {"r": [HEAT]}, change(START + 0.1))
        feed = StateFeed(client, w, lambda e: e.changed)
        feed.read()
        for _ in range(2):
            with self.assertRaises(NeedResync):
                feed.read()
        self.assertEqual(len(client.events), 1)
        self.assertEqual(len(self.read().live(self.now).gaps), 1)
        w.bind(replace(self.g, version=2), START + 1)
        again = StateFeed(Wire(first(), change(START + 1.1)), w, lambda e: e.changed)
        self.assertEqual(again.read(), {})
        self.assertEqual(again.outdated, 1)
        self.assertEqual(again.read()[HEAT], "on")

    def test_revocation_closes_stream_before_reading_pending_events(self):
        w = self.writer()
        client = Wire(first(), change(START + 0.5))
        feed = StateFeed(client, w, lambda e: e.changed)
        feed.read()
        w.revoke()
        with self.assertRaises(PermissionError):
            feed.read()
        self.assertEqual(len(client.events), 1)
        self.assertEqual(feed.readout, [])


if __name__ == "__main__":
    unittest.main()
