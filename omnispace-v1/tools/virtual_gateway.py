"""Connect a native virtual CYD only to the disposable lab. Never persist wire payloads."""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager

from .cyd_host import Unit

DOMAIN = "quanyu_zhilian"


class Gateway:
    def __init__(self, core, binary):
        import paho.mqtt.client as mqtt

        if not core.gateway_lab or os.environ["HOME"] != str(core.folder) or not core.loopback_checks:
            raise RuntimeError("仅可在已确认回环监听的临时子模块实验内启动")
        self.core = core
        self.lock = threading.RLock()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_message = self._receive
        self.client.on_connect = self._connected
        self.client.on_disconnect = self._disconnected
        self.client.on_subscribe = self._subscribed
        self.subscribed = threading.Event()
        self.log = []
        self.dropped = []
        self.hold = set()
        self.failed = False
        self._sessions = []
        self._ids = []
        self._pulse = threading.Event()
        self.started = time.monotonic()
        self.boots = 1
        self.unit = Unit(binary)
        self.prefix = f"qyzl/prototype/v1/gateway/{self.unit.gateway}/"
        try:
            self.client.connect("127.0.0.1", core.broker)
            self.client.loop_start()
            if not self.subscribed.wait(5):
                raise TimeoutError("未连上专用 MQTT")
            self.barrier()
        except BaseException:
            self.close()
            raise

    def _connected(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            self.failed = True
            return
        client.subscribe([(self.prefix + k, 1) for k in ("cmd", "config", "controller", "check")])

    def _subscribed(self, client, userdata, mid, reasons, properties):
        if len(reasons) != 4 or any(r.is_failure for r in reasons):
            self.failed = True
        self.subscribed.set()

    def _disconnected(self, client, userdata, flags, reason, properties):
        self.subscribed.clear()

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()
        self.unit.close()

    def check(self):
        if self.failed:
            raise RuntimeError("虚拟网关或回环传输未通过校验")

    def note(self, kind, **fields):
        with self.lock:
            self.log.append(
                dict(t=round(time.monotonic() - self.started, 6), boot=self.boots, kind=kind, **fields)
            )

    def snapshot(self):
        with self.lock:
            self.check()
            return list(self.log)

    def barrier(self):
        self._pulse.clear()
        self._publish("check", b"check", qos=1)
        if not self._pulse.wait(5):
            raise TimeoutError("MQTT 回环超时")
        self.check()

    def _publish(self, channel, data, qos=0, retained=False):
        queued = self.client.publish(self.prefix + channel, data, qos=qos, retain=retained)
        if queued.rc != 0:
            raise RuntimeError("虚拟网关未连上临时 MQTT")

    def _receive(self, client, userdata, message):
        try:
            kind = message.topic.removeprefix(self.prefix)
            if kind == "check":
                self._pulse.set()
                return
            with self.lock:
                assert (
                    kind in {"cmd", "config", "controller"} and not message.retain and message.qos == 1
                )
                body = json.loads(message.payload)
                assert body["gateway_id"] == self.unit.gateway
                session = body["session_id"]
                if session not in self._sessions:
                    self._sessions.append(session)
                fields = dict(
                    session=self._sessions.index(session) + 1, qos=message.qos, retained=message.retain
                )
                if kind == "controller":
                    fields["seq"] = body["sequence"]
                else:
                    fields["revision"] = body["config_revision"]
                    if kind == "config":
                        fields["room"] = body["room"]
                    else:
                        assert body["action"] in {
                            "set_indicator",
                            "ir.slot.select",
                            "ir.send_parsed",
                            "ir.capture.set",
                        }
                        uid = body["command_id"]
                        if uid not in self._ids:
                            self._ids.append(uid)
                        fields.update(
                            command=self._ids.index(uid) + 1,
                            seq=body["command_seq"],
                            action=body["action"],
                        )
                self.note(kind, **fields)
                replies = self.unit.exchange(kind, message.payload)
                for reply, raw in replies:
                    self._report(reply, raw)
        except Exception:
            # Never format a protocol exception. It could include ephemeral data.
            self.failed = True

    def _report(self, kind, raw, retained=False, release=False):
        data = json.loads(raw)
        held = kind in self.hold and not release
        details = dict(seq=data["sequence"], held=held, retained=retained, release=release)
        if kind == "config_ack":
            details.update(revision=data["config_revision"], error=data["error_code"])
        elif kind == "ack":
            led, ir = self.unit.calls
            details.update(
                command=self._ids.index(data["command_id"]) + 1,
                result=data["result"],
                error=data["error_code"],
                level=data["confidence"],
                leds=led,
                ir=ir,
            )
        else:
            details.update(
                room=data["room"],
                indicator=data["indicator"],
                revision=data["config_revision"],
                uptime_ms=data["uptime_ms"],
            )
        self.note(kind, **details)
        if held:
            self.dropped.append((kind, raw))
        else:
            self._publish(kind, raw, retained=retained)

    def emit(self, kind="hello", retained=False):
        with self.lock:
            self.check()
            if kind not in ("state", "hello"):
                raise ValueError(kind)
            [(reply, body)] = self.unit.exchange(kind)
            assert reply == kind
            self._report(reply, body, retained=retained)
        self.barrier()
        return json.loads(body)["uptime_ms"]

    def reboot(self):
        with self.lock:
            self.unit.restart()
            self.boots += 1
            self.note("reboot")

    def availability(self, online):
        with self.lock:
            self.note("availability", online=online)
            self._publish("availability", b"online" if online else b"offline", retained=True)
        self.barrier()

    @contextmanager
    def withhold(self, *channels):
        if any(k not in {"state", "config_ack", "ack"} for k in channels):
            raise ValueError("仅控制虚拟回报")
        with self.lock:
            if self.hold or self.dropped:
                raise RuntimeError("有待处理的回报")
            self.hold = set(channels)
        try:
            yield
        finally:
            with self.lock:
                self.hold.clear()

    def flush(self, release):
        with self.lock:
            assert not self.hold
            assert self.dropped
            for kind, raw in self.dropped:
                if release:
                    self._report(kind, raw, release=True)
            self.dropped.clear()
        self.barrier()
