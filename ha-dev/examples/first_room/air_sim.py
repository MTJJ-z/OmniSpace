"""Loopback-only MQTT lab. By default one wall second models one minute."""

import json
import time
from datetime import UTC, datetime
from queue import Empty, Queue
from threading import Thread

import paho.mqtt.client as mqtt

SCENARIOS = ["reset", "dry", "offline", "missing", "delay", "silent"]
MIST = "lab/air_mist"
SELECT = "lab/air_scenario"
STAGE = "lab/air_stage"
HUMIDITY = "lab/air_humidity"


def record(topic, payload):
    return {"topic": topic, "payload": payload, "time": datetime.now(UTC).isoformat()}


class Air:
    """Separate actuator commands, device replies and environmental response."""

    def __init__(self, broker):
        self.start = time.monotonic()
        self.seconds_per_minute = 1
        self.commands = []
        self.feedback = []
        self.events = Queue()
        self.tick = self.reply = None
        self.scenario = "reset"
        self.history = []
        self.running = False
        self.rh = 48
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_message = self._receive
        self.client.connect("127.0.0.1", broker)
        self.client.subscribe(
            [(SELECT + "/set", 1), (MIST + "/set", 1), (MIST, 1), ("lab/lamp/set", 1)]
        )
        self.client.loop_start()
        self.worker = Thread(target=self._run, daemon=True)
        self.worker.start()

    def close(self):
        self.events.put(None)
        self.worker.join(6)
        self.client.disconnect()
        self.client.loop_stop()

    def send(self, topic, value):
        if isinstance(value, dict):
            value = json.dumps(value, ensure_ascii=False)
        info = self.client.publish(topic, value, qos=1, retain=True)
        info.wait_for_publish(5)
        if not info.is_published():
            raise TimeoutError(topic)

    def _entity(self, entity, name, device=None, **config):
        domain, short = entity.split(".")
        config.update(
            unique_id=short, default_entity_id=entity, name=name, state_topic="lab/" + short
        )
        if device:
            key, title = device
            config["device"] = {
                "identifiers": [key],
                "name": title,
                "manufacturer": "全域 · 隔离模拟",
            }
        self.send(f"homeassistant/{domain}/{short}/config", config)

    def _probe(self, key, title, kind, name, unit, initial):
        short = key + "_" + kind
        topic = "lab/" + short
        self.send(topic + "/availability", "online")
        self.send(topic, initial)
        self._entity(
            "sensor." + short,
            name,
            (key, title),
            device_class=kind,
            unit_of_measurement=unit,
            availability_topic=topic + "/availability",
        )

    def extra(self):
        self._probe("spare", "备用温湿度传感器", "humidity", "湿度", "%", 51)

    def discover(self):
        self.send("lab/qyzl_desk", "OFF")
        self._entity(
            "light.qyzl_desk",
            "灯光",
            ("qyzl_desk", "客厅台灯"),
            command_topic="lab/lamp/set",
            optimistic=False,
        )
        self._probe("air", "客厅温湿度传感器", "temperature", "温度", "°C", 24)
        self._probe("air", "客厅温湿度传感器", "humidity", "湿度", "%", 48)
        self._entity(
            "switch.air_mist",
            "雾化开关",
            ("air_mist", "客厅加湿器"),
            availability_topic=MIST + "/availability",
            command_topic=MIST + "/set",
            optimistic=False,
        )
        self._entity(
            "select.air_scenario", "隔离模拟场景", options=SCENARIOS, command_topic=SELECT + "/set"
        )
        self._entity(
            "sensor.air_stage", "模拟客厅进度", json_attributes_topic=STAGE + "/attributes"
        )
        for key, title in (("air_mist", "客厅加湿器"), ("qyzl_desk", "客厅台灯")):
            self.send(f"lab/{key}_power", 0)
            availability = {"availability_topic": MIST + "/availability"} if key == "air_mist" else {}
            self._entity(
                f"sensor.{key}_power", "模拟功率", (key, title),
                device_class="power", unit_of_measurement="W", **availability,
            )
        self.events.put((SELECT + "/set", "reset"))

    def _receive(self, client, userdata, message):
        if message.retain and message.topic != MIST:
            return
        value = message.payload.decode()
        if message.topic == MIST and value in ("ON", "OFF"):
            self.feedback.append(record(MIST, value))
        self.events.put((message.topic, value))

    def _stage(self, code, text):
        elapsed = round((time.monotonic() - self.start) / self.seconds_per_minute)
        self.history.append(f"{elapsed} 分 · {text}")
        self.history = self.history[-20:]
        self.send(
            STAGE + "/attributes",
            {"history": self.history, "scenario": self.scenario, "elapsed_minutes": elapsed,
             "seconds_per_minute": self.seconds_per_minute},
        )
        self.send(STAGE, code)

    def _begin(self, scenario):
        self.start = time.monotonic()
        self.scenario = scenario
        self.history = []
        self.tick = self.reply = None
        self.rh = 48
        self.running = False
        self.send(MIST, "OFF")
        self.send(MIST + "/availability", "offline" if scenario == "offline" else "online")
        self.send(HUMIDITY, self.rh)
        self.send(SELECT, scenario)
        if scenario == "reset":
            self._stage("ready", "模拟客厅已复位 · 湿度 48%，加湿器关闭")
        else:
            self._stage("drying", f"开始变干 · 48%，{self.seconds_per_minute} 秒模拟 1 分钟")
            self.tick = time.monotonic() + self.seconds_per_minute

    def _command(self, value):
        self.commands.append(record(MIST + "/set", value))
        if self.scenario == "offline":
            self._stage("offline", "设备离线，指令无法执行")
            return
        action = "启动" if value == "ON" else "停止"
        delayed = self.scenario == "delay" and value == "ON"
        self.reply = None
        if self.scenario == "silent" and value == "ON":
            self._stage("silent", "收到启动指令，模拟设备不回报，湿度不升")
            return
        wait = 6 if delayed else 1
        self._stage(
            "delay" if delayed else ("waiting" if value == "ON" else "stopping"),
            f"收到{action}指令，等待设备回报（模拟 {wait} 分钟）",
        )
        self.reply = time.monotonic() + wait * self.seconds_per_minute, value

    def _reported(self, value):
        self.send("lab/air_mist_power", 25 if value == "ON" else 0)
        if self.running == (value == "ON"):
            return
        self.running = value == "ON"
        if self.running:
            self._stage("running", "加湿器回报运行，开始增湿")
            self.tick = time.monotonic() + self.seconds_per_minute
        else:
            self.tick = None
            self._stage("done", f"加湿器回报停机，湿度 {self.rh}%")

    def _minute(self):
        self.tick = None
        if self.scenario == "missing":
            self.send(HUMIDITY, "None")
            self._stage("missing", "探头湿度缺测，无法判断是否越阈")
            return
        self.rh += 2 if self.running else -3
        self.send(HUMIDITY, self.rh)
        if self.running and self.rh > 55:
            self._stage("stopping", f"湿度 {self.rh}% > 55%，等待 HA 停机指令")
        elif not self.running and self.rh < 40:
            if self.scenario == "offline":
                self._stage("offline", "湿度低于 40%，加湿器离线，无法启动")
            else:
                self._stage("waiting", f"湿度 {self.rh}% < 40%，等待 HA 启动指令")
        else:
            self._stage("running" if self.running else "drying", f"湿度 {self.rh}%")
            self.tick = time.monotonic() + self.seconds_per_minute

    def _run(self):
        while True:
            deadlines = [t for t in (self.tick, self.reply and self.reply[0]) if t is not None]
            timeout = max(0, min(deadlines) - time.monotonic()) if deadlines else None
            try:
                event = self.events.get(timeout=timeout)
            except Empty:
                if self.reply and self.reply[0] <= time.monotonic():
                    _, value = self.reply
                    self.reply = None
                    self.send(MIST, value)
                else:
                    self._minute()
                continue
            if event is None:
                return
            topic, value = event
            if topic == SELECT + "/set" and value in SCENARIOS:
                self._begin(value)
            elif topic == "lab/lamp/set" and value in ("ON", "OFF"):
                self.commands.append(record(topic, value))
                self.send("lab/qyzl_desk", value)
                self.send("lab/qyzl_desk_power", 8 if value == "ON" else 0)
                self.feedback.append(record("lab/qyzl_desk", value))
            elif topic == MIST + "/set" and value in ("ON", "OFF"):
                self._command(value)
            elif topic == MIST and value in ("ON", "OFF"):
                self._reported(value)
