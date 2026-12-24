"""HA channel semantics cannot be inferred from a reused address or a state value."""

import unittest
from dataclasses import replace

from omni.h07 import START
from omni.ingress import Ingress
from omni.native import Metadata, checked_binding, compatible, describe
from omni.world import Binding
from tests.test_capture import Harness


class MetadataTests(unittest.TestCase):
    def test_measurement_and_aggregation(self):
        for device_class, unit, base in (
            ("temperature", "°C", "°C"),
            ("temperature", "°F", "°C"),
            ("temperature", "K", "°C"),
            ("humidity", "%", "%"),
            ("power", "kW", "W"),
            ("power", "W", "W"),
        ):
            for period in (None, "measurement"):
                hint = describe("sensor", Metadata(device_class, period, unit))
                self.assertEqual(
                    (hint.resolution, hint.feature, hint.unit), ("auto", device_class, base)
                )
            for period in ("total", "total_increasing", "measurement_angle"):
                self.assertEqual(
                    describe("sensor", Metadata(device_class, period, unit)).resolution, "reject"
                )
        for kind, unit in (
            ("temperature", None),
            ("power", "kWh"),
            ("humidity", "W"),
            ("battery", "%"),
        ):
            self.assertEqual(describe("sensor", Metadata(kind, None, unit)).resolution, "reject")
        self.assertEqual(describe("sensor", Metadata(None, None, "%")).resolution, "manual")

    def test_distinct_boolean_meanings(self):
        pir = Binding("p", "occupied", "binary_sensor.p", "mqtt", "uid", "source")
        self.assertTrue(compatible(pir, Metadata("occupancy")))
        for other in ("light", "motion", "door", "moisture", None):
            self.assertFalse(compatible(pir, Metadata(other)))
        self.assertFalse(compatible(replace(pir, verified=False), Metadata("occupancy")))
        self.assertTrue(compatible(replace(pir, feature="water"), Metadata()))
        self.assertFalse(compatible(replace(pir, feature="water"), Metadata("moisture")))
        switch = replace(pir, entity="switch.occupied")
        self.assertFalse(compatible(switch, Metadata()))
        self.assertTrue(compatible(replace(switch, feature="heating"), Metadata()))
        self.assertEqual(describe("event", Metadata("button")).reason, "event")

    def test_registry_origin_and_override_checked_independently(self):
        b = Binding("ha/1", "occupied", "binary_sensor.indicator", "mqtt", "uid", "source")
        identity = dict(
            entity_id=b.entity,
            device_id="1",
            platform=b.platform,
            unique_id=b.uid,
            original_device_class="occupancy",
            device_class=None,
        )
        self.assertTrue(checked_binding(b, identity).trusted)
        self.assertTrue(checked_binding(b, dict(identity, device_class="occupancy")).trusted)
        for fields in (
            dict(device_class="door"),
            dict(original_device_class="door", device_class="occupancy"),
            dict(original_device_class=None),
            dict(platform="other"),
            dict(device_id="2"),
            dict(entity_id="binary_sensor.alias"),
            dict(unique_id="replacement"),
            dict(original_device_class=[]),
        ):
            with self.subTest(fields=fields):
                self.assertFalse(checked_binding(b, identity | fields).trusted)
        for field in ("device_class", "original_device_class"):
            other = identity.copy()
            del other[field]
            self.assertFalse(checked_binding(b, other).trusted)
        self.assertFalse(checked_binding(replace(b, verified=False), identity).trusted)

    def test_current_and_setpoint_in_separate_channels(self):
        meta = Metadata(unit="°C")
        self.assertEqual(describe("climate", meta, "state").feature, "mode")
        self.assertEqual(describe("climate", meta, "temperature").feature, "setpoint")
        self.assertEqual(describe("climate", meta, "current_temperature").feature, "temperature")
        self.assertEqual(describe("climate", meta, "media_title").resolution, "reject")
        self.assertEqual(describe("media_player", Metadata("tv")).feature, "playing")


class IngressTypes(Harness):
    def test_new_value_with_other_metadata_does_not_reuse_old_type(self):
        writer = self.collect(replace(self.grant, origin="isolated_ha"))
        writer.bind(self.g, START - 20)
        port = Ingress(writer)
        port.baseline([])

        def observe(address, value, attrs, status, expected=None):
            self.now += 1
            b = self.g.lookup(address)
            stamp = self.now
            self.assertTrue(
                port.push(
                    {"entity_id": address, "state": value, "attributes": attrs},
                    registry=b.registry,
                    version=self.g.version,
                    event_id=f"now{stamp}",
                    observed_at=stamp,
                    occurred_at=stamp,
                    received_at=stamp,
                    available_at=stamp,
                )
            )
            self.assertEqual(port.drain(), 1)
            actual = self.read().live(stamp).fact(*b.slot)
            self.assertEqual(actual.validity, status)
            self.assertEqual(actual.value, expected)

        humid = {"device_class": "humidity", "unit_of_measurement": "%"}
        observe("sensor.bath_rh", "42", humid, "valid", 42)
        observe("sensor.bath_rh", "42", dict(humid, device_class="battery"), "invalid")
        observe("sensor.bath_rh", "80", {"device_class": "humidity"}, "invalid")
        observe(
            "sensor.bath_t",
            "68",
            {"device_class": "temperature", "unit_of_measurement": "°F"},
            "valid",
            20,
        )
        observe("sensor.bath_t", "22", {"device_class": "temperature"}, "invalid")
        observe("binary_sensor.bath", "off", {"device_class": "occupancy"}, "valid", False)
        observe("binary_sensor.bath", "off", {"device_class": "door"}, "invalid")
        observe("binary_sensor.bath", "off", {"device_class": "occupancy", "restored": True}, "invalid")
        observe("media_player.tv", "on", {"media_title": "omit-me"}, "invalid")
        observe("media_player.tv", "playing", {}, "valid", True)
        self.assertNotIn(b"omit-me", self.db.read_bytes())
