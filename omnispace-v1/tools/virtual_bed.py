"""MQTT instruments with no external address option. Only for disposable("bed")."""

from __future__ import annotations

import json
import os
import threading
import time

from omni.world import MASTER, seed

from .bed_trial import gate as g


class Devices:
    def __init__(self, core):
        import paho.mqtt.client as mqtt

        assert (
            core.trial
            and str(core.folder) == os.environ["OMNI_TRIAL_ROOT"]
            and core.trial == os.environ["OMNI_TRIAL_ID"]
        )
        assert core.broker == int(os.environ["OMNI_TRIAL_BROKER"])
        self.nonce = core.trial
        self.core = core
        self.prefix = "omni_trial/" + core.trial + "/"
        self.counter = 0
        self.commands = []
        self.ack = threading.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_message = self.receive
        self.client.connect("127.0.0.1", core.broker)
        self.client.subscribe([(self.prefix + "cmd", 1), (self.prefix + "barrier", 1)])
        self.client.loop_start()
        self.barrier()

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()

    def receive(self, client, userdata, msg):
        if msg.topic == self.prefix + "barrier":
            self.ack.set()
        elif msg.topic == self.prefix + "cmd":
            self.commands.append(
                dict(
                    command=json.loads(msg.payload),
                    received=time.time(),
                    retained=msg.retain,
                    qos=msg.qos,
                )
            )

    def barrier(self):
        self.ack.clear()
        self.client.publish(self.prefix + "barrier", "check", qos=1)
        assert self.ack.wait(5), "no broker acknowledgement"

    def _publish(self, topic, raw):
        info = self.client.publish(topic, raw, qos=1, retain=True)
        info.wait_for_publish(timeout=5)
        if not info.is_published():
            raise TimeoutError("未提交虚拟观测")

    def availability(self, key, online):
        self._publish(self.prefix + g.TAGS[key] + "/availability", "online" if online else "offline")

    def discover(self, key, *, pir_class="occupancy"):
        if pir_class not in ("occupancy", "door", "motion", "moisture"):
            raise ValueError("试验不允许该类型")
        tag = g.TAGS[key]
        uid = g.scoped(self.nonce, key)
        topic = self.prefix + tag
        domain = key.split(".")[0]
        info = dict(
            name=tag,
            unique_id=uid,
            default_entity_id=key,
            device=dict(identifiers=[uid], name="Virtual " + tag),
            availability_topic=topic + "/availability",
            json_attributes_topic=topic,
        )
        if domain == "climate":
            # Climate is strictly an observation channel. The disposable
            # review service alone can send the combined fixed command.
            info.update(
                optimistic=False,
                modes=["off", "heat", "cool"],
                mode_state_topic=topic,
                mode_state_template="{{ value_json.mode }}",
                temperature_state_topic=topic,
                temperature_state_template="{{ value_json.setpoint }}",
                temperature_unit="C",
                min_temp=16,
                max_temp=32,
            )
        else:
            info.update(state_topic=topic, value_template="{{ value_json.value }}")
            if key == g.TEMP:
                info.update(device_class="temperature", unit_of_measurement="°C")
            if key == g.PIR:
                info.update(device_class=pir_class)
        self._publish("homeassistant/" + domain + "/" + uid + "/config", json.dumps(info))
        self.availability(key, True)

    def publish(self, key, value, *, age=0, cause="fixture", target=None, sampled=None):
        if sampled is not None and age:
            raise ValueError("请指定采样时刻或样本年龄中的一项")
        self.counter += 1
        attrs = dict(
            sampled=time.time() - age if sampled is None else sampled, serial=self.counter, cause=cause
        )
        if key in (g.AC, g.SPARE):
            attrs.update(mode=value, setpoint=target)
        else:
            attrs["value"] = value
        self._publish(self.prefix + g.TAGS[key], json.dumps(attrs, allow_nan=False))
        return self.counter

    def states(self, ha):
        return {v["entity_id"]: v for v in ha.call("get_states") if v["entity_id"] in g.TAGS}

    def wait(self, ha, key, counter, value, target=None):
        def seen():
            s = self.states(ha).get(key) or {}
            a = s.get("attributes", {})
            if a.get("serial") != counter:
                return
            match = s["state"] == str(value).lower() or (
                type(value) in (float, int) and s["state"] == str(float(value))
            )
            if match and (target is None or a.get("temperature") == target):
                return s

        try:
            return self.core.lab.wait(seen, 12)
        except TimeoutError as exc:
            states = self.states(ha)
            raise TimeoutError(
                key, value, states.get(key, {}).get("state"), states.get(key, {}).get("attributes")
            ) from exc

    def report(self, ha, key, value, *, age=0, cause="fixture", target=None):
        i = self.publish(key, value, age=age, cause=cause, target=target)
        return self.wait(ha, key, i, value, target)

    def reset(self, ha, temperature=22, occupied="OFF", stale=False):
        self.availability(g.AC, True)
        self.report(ha, g.TEMP, temperature, age=180 if stale else 0)
        self.report(ha, g.PIR, occupied)
        self.report(ha, g.AC, "off", target=20)
        self.report(ha, g.IR, "idle")

    def setup(self, ha):
        self.core.setup_mqtt()
        for key in g.TAGS:
            self.discover(key)
        self.reset(ha)
        self.report(ha, g.SPARE, "off", target=20)
        rows = {
            e["entity_id"]: e
            for e in ha.call("config/entity_registry/list")
            if e["entity_id"] in g.TAGS
        }
        assert len(rows) == len(g.TAGS)
        assert all(
            e["unique_id"] == g.scoped(self.nonce, key) and e["platform"] == "mqtt"
            for key, e in rows.items()
        )
        self.ids = {key: e["device_id"] for key, e in rows.items()}
        self.model = seed()
        for space in self.model["spaces"]:
            if space["type"] == "room":
                if space["id"] == MASTER or space["key"] == "bed2":
                    area = ha.call("config/area_registry/create", name=space["key"])
                    assert area["area_id"] == space["key"]
                else:
                    space["ha"].pop("area_id", None)
        for key in g.TAGS:
            self.move(ha, key, "bed2" if key == g.SPARE else "master")
        ha.call("config/area_registry/update", area_id="master", temperature_entity_id=g.TEMP)
        base = ha.get()
        ha.call("quanyu_zhilian/spatial_model/set", model=base["editable_seed"], expected=base["model"])
        ha.call("quanyu_zhilian/spatial_model/set", model=self.model, expected=base["editable_seed"])
        house = ha.get()["ha_snapshot"]["house"]
        assert house["rooms"][MASTER]["temperature_entity_id"] == g.TEMP
        assert all(house["nodes"]["ha/" + self.ids[k]]["frame"] == MASTER for k in g.REQUIRED)

    def move(self, ha, key, area):
        return ha.call("config/device_registry/update", device_id=self.ids[key], area_id=area)


def service(ha, method, **data):
    result = ha.call(
        "call_service", domain="omni_trial", service=method, service_data=data, return_response=True
    )
    return result["response"]


def control(ha, task, op="begin", mode="observe"):
    return service(ha, "control", task=task, op=op, mode=mode)


def review(ha, plan):
    return service(ha, "review", plan=plan)
