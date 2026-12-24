"""MQTT observation-only probes for the disposable bedroom harness."""

from __future__ import annotations

import json
import time
from copy import deepcopy
from pathlib import Path

from omni.native import checked_binding
from omni.world import BATH, Binding, project

HOME = "Core-bath"
KITCHEN = "room:kitchen"
PIR = "binary_sensor.omni_bath_pir"
LAMP = "binary_sensor.omni_bath_lamp"
WATER = "binary_sensor.omni_bath_water"
HUM = "sensor.omni_bath_rh"
OUTSIDE = "binary_sensor.omni_kitchen_water"
CHANNELS = {PIR: "occupied", LAMP: "light", WATER: "water", HUM: "humidity"}
INITIAL = {PIR: False, LAMP: False, WATER: False, HUM: 48}


class Fixture:
    """Controlled emitter separate from the non-admin account that will subscribe."""

    def __init__(self, bed):
        self.bed = bed
        self.topics = {}
        self.uid = {}
        self.stamps = []
        self.ids = {}
        self.writes = 0

    def discover(self, key):
        domain, tag = key.split(".")
        special = {
            PIR: {"device_class": "occupancy"},
            LAMP: {"device_class": "light"},
            HUM: {"device_class": "humidity", "unit_of_measurement": "%"},
        }.get(key, {})
        uid = "instrument_" + self.bed.nonce + "_" + tag
        topic = self.bed.prefix + "signals/" + tag
        self.topics[key] = topic
        self.uid[key] = uid
        config = dict(
            name=tag,
            unique_id=uid,
            default_entity_id=key,
            device=dict(identifiers=[uid], name="Virtual " + tag),
            state_topic=topic,
            availability_topic=topic + "/availability",
        )
        self.bed._publish(
            "homeassistant/" + domain + "/" + uid + "/config", json.dumps(config | special)
        )
        self.bed._publish(topic + "/availability", "online")

    def emit(self, key, value):
        if key == HUM:
            assert type(value) is int and 0 <= value <= 100
            encoded = str(value)
        else:
            assert type(value) is bool
            encoded = "ON" if value else "OFF"
        self.writes += 1
        stamp = time.time()
        if key in CHANNELS:
            self.stamps.append((key, encoded.lower(), stamp))
        self.bed._publish(self.topics[key], encoded)
        return stamp

    def verify(self, ha, key, value):
        target = value if key == HUM else ("on" if value else "off")
        row = self.bed.core.lab.await_state(ha, key, target)
        assert row["entity_id"] == key

    def sampled(self, item):
        return next(
            (
                stamp
                for key, v, stamp in reversed(self.stamps)
                if key == item.entity
                and v == item.state.lower().removesuffix(".0")
                and stamp <= item.changed
            ),
            None,
        )

    def setup(self, ha):
        self.bed.setup(ha)
        model = deepcopy(self.bed.model)
        for room in model["spaces"]:
            if room["id"] in (BATH, KITCHEN):
                name = room["key"]
                area = ha.call("config/area_registry/create", name=name)
                assert area["area_id"] == name
                room["ha"]["area_id"] = name
        ha.call("quanyu_zhilian/spatial_model/set", model=model, expected=self.bed.model)
        self.bed.model = model
        for key in (*CHANNELS, OUTSIDE):
            self.discover(key)
            value = 50 if key == HUM else key != OUTSIDE
            self.emit(key, value)
            self.verify(ha, key, value)
        registry = self.registry(ha)
        for key in (*CHANNELS, OUTSIDE):
            entry = registry[key]
            self.ids[key] = entry["device_id"]
            self.move(ha, key, KITCHEN if key == OUTSIDE else BATH)
        assert len(set(self.ids.values())) == len(CHANNELS) + 1
        self.bed.barrier()

    def registry(self, ha):
        entries = {k: ha.call("config/entity_registry/get", entity_id=k) for k in self.uid}
        assert len(entries) == len(self.uid)
        for key, row in entries.items():
            assert row["platform"] == "mqtt" and row["unique_id"] == self.uid[key] and row["device_id"]
        return entries

    def move(self, ha, key, room):
        assert room in (KITCHEN, BATH)
        ha.call("config/device_registry/update", device_id=self.ids[key], area_id=room.split(":")[1])

    def graph(self, ha, version, water_room=BATH):
        registry = self.registry(ha)
        snap = ha.get()
        assert snap["model"] == self.bed.model
        house = snap["ha_snapshot"]["house"]
        assert house["nodes"]["ha/" + self.ids[OUTSIDE]]["frame"] == KITCHEN
        bindings = []
        for key, feature in CHANNELS.items():
            row = registry[key]
            assert row["device_id"] == self.ids[key]
            node = "ha/" + row["device_id"]
            parent = house["nodes"][node]["frame"]
            assert parent == (water_room if key == WATER else BATH)
            bindings.append(
                checked_binding(
                    Binding(
                        node,
                        feature,
                        key,
                        "mqtt",
                        row["unique_id"],
                        "source/" + row["unique_id"],
                        target=parent,
                        unit="%" if key == HUM else None,
                    ),
                    row,
                )
            )
        return project(HOME, version, self.bed.model, bindings, house=house)

    def audit(self):
        # Only the task-id tombstones written by this one-use HA fixture.
        self.bed.barrier()
        marker = Path(self.bed.core.folder) / ".storage" / "omni_trial.started"
        tasks = json.loads(marker.read_bytes())["data"] if marker.is_file() else []
        assert isinstance(tasks, list)
        return dict(tasks=len(tasks), commands=len(self.bed.commands), at=time.time())
