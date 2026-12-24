import json
import os
import subprocess
import sys
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from omni.ha_stream import EntityStream, NeedResync
from omni.journal import Grant
from omni.world import LIVING

HUM = "sensor.air_humidity"
MIST = "switch.air_mist"
GRANT = Grant(
    "test",
    "air",
    "unknown",
    (LIVING,),
    ((HUM, "state"), (MIST, "state")),
    ("replay",),
    100,
    500,
    origin="isolated_ha",
)


def baseline():
    return {
        "a": {
            HUM: {
                "s": "48",
                "a": {"unit_of_measurement": "%", "friendly_name": "private", "media_title": "private"},
                "lc": 105.7,
                "c": {"user_id": "private"},
            },
            MIST: {"s": "off", "a": {"assumed_state": False}, "lc": 105.8},
            "camera.room": {"s": "private", "a": {}, "lc": 106},
        }
    }


class EntityStreamTests(unittest.TestCase):
    def setUp(self):
        self.stream = EntityStream(GRANT)

    def test_channel_scope_and_projection(self):
        for changed in (
            replace(GRANT, origin="simulation"),
            replace(GRANT, channels=((HUM, "temperature"),)),
        ):
            with self.assertRaises(PermissionError):
                EntityStream(changed)
        readings = self.stream.read(baseline())
        self.assertEqual([r.entity for r in readings], [HUM, MIST])
        self.assertNotIn("private", json.dumps([asdict(r) for r in readings]))
        self.assertNotIn("private", str(self.stream.meta))
        self.assertEqual(readings[0].changed, 105.7)
        self.assertEqual(readings[0].unit, "%")
        self.assertEqual(readings[1].payload()["state"], "off")

    def test_context_is_not_a_sample_and_retransmit_is_stable(self):
        self.stream.read(baseline())
        self.assertEqual(self.stream.read({"c": {MIST: {"+": {"lu": 106.4, "c": "other"}}}}), [])
        self.assertEqual(self.stream.read({"c": {HUM: {"+": {"a": {"friendly_name": "private"}}}}}), [])
        self.assertEqual(self.stream.read({"r": ["camera.room"]}), [])
        update = {"c": {HUM: {"+": {"s": "39", "lc": 109.891, "c": "c1"}}}}
        first = self.stream.read(update)[0]
        update["c"][HUM]["+"]["c"] = "c2"
        again = self.stream.read(update)[0]
        self.assertEqual(first.event_id, again.event_id)
        self.assertEqual(first.unit, "%")
        self.assertEqual(first.state, "39")
        self.assertFalse(first.assumed)
        self.assertEqual(again.changed, 109.891)
        # A replacement unit must be checked with the new value.
        update["c"][HUM]["+"]["a"] = {"unit_of_measurement": "W", "assumed_state": True}
        third = self.stream.read(update)[0]
        self.assertEqual(third.unit, "W")
        self.assertTrue(third.assumed)

    def test_changed_identity_or_metadata_requires_new_subscription(self):
        for bad in (
            {"r": [HUM]},
            baseline(),
            {"c": {HUM: {"+": {}, "-": {"a": ["unit_of_measurement"]}}}},
            {"c": {HUM: {"+": {"s": "39", "lc": True}}}},
            {"c": {HUM: {"+": {"s": "39", "lc": float("nan")}}}},
            {"c": {MIST: {"+": {"a": {"assumed_state": True}}}}},
            {"c": {MIST: {"+": {"s": "on"}}}},
        ):
            stream = EntityStream(GRANT)
            stream.read(baseline())
            with self.assertRaises(NeedResync):
                stream.read(bad)
            self.assertEqual(stream.meta, {})
            with self.assertRaises(NeedResync):
                stream.read(baseline())
        with self.assertRaises(NeedResync):
            self.stream.read({"a": {}})

    def test_quantity_change_ends_subscription_even_before_next_state(self):
        initial = baseline()
        initial["a"][HUM]["a"].update(device_class="humidity", state_class="measurement")
        for delta in (
            {"+": {"a": {"device_class": "battery"}}},
            {"+": {"a": {"state_class": "total"}}},
            {"+": {"s": "39", "lc": 110, "a": {"device_class": "battery"}}},
            {"+": {"s": "39", "lc": 110, "a": {"state_class": "total_increasing"}}},
            {"+": {"lu": 106}, "-": {"a": ["device_class"]}},
            {"+": {"lu": 106}, "-": {"a": ["state_class"]}},
        ):
            stream = EntityStream(GRANT)
            stream.read(initial)
            with self.subTest(delta=delta), self.assertRaises(NeedResync):
                stream.read({"c": {HUM: delta}})
            self.assertTrue(stream.stopped)
            self.assertEqual(stream.meta, {})

    def test_class_metadata_is_allowlisted_not_interpreted_from_label(self):
        initial = baseline()
        initial["a"][HUM]["a"].update(device_class="humidity", state_class="measurement")
        self.stream.read(initial)
        update = {"c": {HUM: {"+": {"s": "46", "lc": 113}}}}
        reading = self.stream.read(update)[0]
        attrs = reading.payload()["attributes"]
        self.assertEqual(attrs["device_class"], "humidity")
        self.assertEqual(attrs["state_class"], "measurement")
        self.assertNotIn("private", str(attrs))
        for field in ("device_class", "state_class", "unit_of_measurement"):
            initial["a"][HUM]["a"][field] = "private"
        stream = EntityStream(GRANT)
        readings = stream.read(initial)
        self.assertNotIn("private", str(readings) + str(stream.meta))

    def test_guard_loaded_and_denies_nonloopback_without_networking(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONPATH=str(root / "tools/offline"))
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                """
import socket, sitecustomize as g
assert g.OMNI_LOOPBACK
class Probe:
    family = socket.AF_INET
for addr in ('localhost','127.0.0.1','::1'):
    g._local_only('socket.connect',(Probe(),(addr,123)))
for addr in ('', '0.0.0.0', '::','192.0.2.1','router.example'):
    try:
        g._local_only('socket.connect',(Probe(),(addr,123)))
    except PermissionError: continue
    raise AssertionError('missed non-loopback socket')
""",
            ],
            capture_output=True,
            env=env,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
