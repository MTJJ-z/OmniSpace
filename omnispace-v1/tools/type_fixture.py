"""Synthetic profiles and an independent oracle for the disposable HA type experiment."""

from __future__ import annotations

import json
from contextlib import closing

from omni.native import Metadata

from .bed_trial import gate as g
from .virtual_signals import HUM, LAMP, PIR, WATER

# Extra MQTT endpoints stay in the private broker. Neither the sampler nor
# the policy issues any commands on these switch/light discovery topics.
EXTRA = {
    "sensor.omni_qty_a": (
        "0.9",
        {"device_class": "power", "unit_of_measurement": "kW", "state_class": "measurement"},
    ),
    "sensor.omni_qty_b": ("900", {"device_class": "power", "unit_of_measurement": "W"}),
    "sensor.omni_qty_c": (
        "18.3",
        {"device_class": "energy", "unit_of_measurement": "kWh", "state_class": "total_increasing"},
    ),
    "sensor.omni_qty_d": (
        "74",
        {"device_class": "battery", "unit_of_measurement": "%", "state_class": "measurement"},
    ),
    "sensor.omni_qty_e": ("74", {"unit_of_measurement": "%"}),
    "sensor.omni_qty_f": ("22", {"unit_of_measurement": "°C"}),
    "sensor.omni_qty_g": (
        "22.5",
        {"device_class": "temperature", "unit_of_measurement": "°C", "state_class": "measurement"},
    ),
    "sensor.omni_qty_h": (
        "74",
        {"device_class": "humidity", "unit_of_measurement": "%", "state_class": "measurement"},
    ),
    "binary_sensor.omni_bit_a": ("OFF", {"device_class": "motion"}),
    "binary_sensor.omni_bit_b": ("OFF", {"device_class": "door"}),
    "binary_sensor.omni_bit_c": ("OFF", {"device_class": "moisture"}),
    "binary_sensor.omni_bit_d": ("OFF", {"device_class": "window"}),
    "switch.omni_toggle": ("OFF", {}),
    "light.omni_bulb": ("OFF", {}),
    "event.omni_key": (
        '{"event_type":"press"}',
        {"device_class": "button", "event_types": ["press", "release"]},
    ),
}

# Ground truth from the test rig, not a suggestion to derive meaning from entity names.
# Missing field values are tested separately from the semantics of their channels.
EXPECTED = {
    (g.TEMP, "state"): "temperature",
    (g.PIR, "state"): "occupied",
    (g.AC, "state"): "mode",
    (g.AC, "temperature"): "setpoint",
    (g.AC, "current_temperature"): "temperature",
    (g.IR, "state"): "manual",
    (PIR, "state"): "occupied",
    (LAMP, "state"): "light",
    (HUM, "state"): "humidity",
    (WATER, "state"): "manual",
    ("sensor.omni_qty_a", "state"): "power",
    ("sensor.omni_qty_b", "state"): "power",
    ("sensor.omni_qty_c", "state"): "reject",
    ("sensor.omni_qty_d", "state"): "reject",
    ("sensor.omni_qty_e", "state"): "manual",
    ("sensor.omni_qty_f", "state"): "manual",
    ("sensor.omni_qty_g", "state"): "temperature",
    ("sensor.omni_qty_h", "state"): "humidity",
    ("binary_sensor.omni_bit_a", "state"): "motion",
    ("binary_sensor.omni_bit_b", "state"): "door",
    ("binary_sensor.omni_bit_c", "state"): "moisture",
    ("binary_sensor.omni_bit_d", "state"): "window",
    ("switch.omni_toggle", "state"): "manual",
    ("light.omni_bulb", "state"): "light",
    ("event.omni_key", "state"): "reject",
}
ADDRESSES = sorted({key for key, _ in EXPECTED})


def prime_event(ha, bed, entity, topic, value):
    # Registry visibility can precede MQTT subscription. Establish delivery
    # with a release marker before publishing the single test press.
    def status():
        return next((r for r in ha.call("get_states") if r["entity_id"] == entity), {})

    def send(data):
        info = bed.client.publish(topic, data, qos=1, retain=False)
        info.wait_for_publish(timeout=4)
        assert info.is_published()

    def ready():
        if status().get("attributes", {}).get("event_type") == "release":
            return True
        send('{"event_type":"release"}')
        return False

    bed.core.lab.wait(status, 8)
    bed.core.lab.wait(ready, 8)
    send(value)
    bed.core.lab.wait(lambda: status()["attributes"].get("event_type") == "press", 8)


def prepare(ha, bed):
    for entity, (value, fields) in EXTRA.items():
        domain, tag = entity.split(".")
        uid = "channel_" + bed.nonce + "_" + tag
        topic = bed.prefix + "features/" + tag
        config = dict(name=tag, unique_id=uid, default_entity_id=entity, state_topic=topic, **fields)
        if domain in ("switch", "light"):
            config.update(command_topic=topic + "/unused", optimistic=False)
        bed._publish(f"homeassistant/{domain}/{uid}/config", json.dumps(config))
        if domain == "event":
            prime_event(ha, bed, entity, topic, value)
        else:
            bed._publish(topic, value)

    def active():
        rows = {e["entity_id"]: e["state"] for e in ha.call("get_states") if e["entity_id"] in EXTRA}
        return len(rows) == len(EXTRA) and all(
            x not in ("unknown", "unavailable") for x in rows.values()
        )

    try:
        bed.core.lab.wait(active, 12)
    except TimeoutError as exc:
        rows = {e["entity_id"]: e["state"] for e in ha.call("get_states") if e["entity_id"] in EXTRA}
        raise ValueError(
            "未就绪", sorted(k for k in EXTRA if rows.get(k) in (None, "unknown", "unavailable"))
        ) from exc


def inventory(login):
    with closing(login()) as client:
        client.call("subscribe_entities", entity_ids=ADDRESSES)
        wire = json.loads(client.ws.recv())
        assert wire["type"] == "event" and wire["id"] == client.seq == 1
        states = wire["event"]["a"]
        assert set(states) == set(ADDRESSES)
        rows = []
        for entity, attr in EXPECTED:
            row = states[entity]
            attrs = row.get("a", {})
            meta = Metadata().update(attrs, climate=entity.startswith("climate."))
            # Retain metadata and a missingness flag only. No event time, value,
            # title, user, context, or arbitrary device attributes in this export.
            value = row["s"] if attr == "state" else attrs.get(attr)
            rows.append(
                dict(
                    entity=entity,
                    attribute=attr,
                    unit=meta.unit,
                    device_class=meta.device_class,
                    state_class=meta.state_class,
                    present=value not in (None, "unknown", "unavailable"),
                )
            )
    return rows
