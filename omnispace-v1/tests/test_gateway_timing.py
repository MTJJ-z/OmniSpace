"""Hold the virtual reply until both HA and the MQTT side have crossed their own boundary."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tools.ha_gateway import normal


class Delayed:
    """HA can disable a target before the corresponding MQTT message has arrived."""

    def __init__(self, reply="ok"):
        self.reply = reply
        self.core = SimpleNamespace(lab=SimpleNamespace(wait=self.wait))
        self.events = [dict(kind="cmd")] * 2
        self.events.extend(
            [
                dict(kind="config", room="书房", boot=1, revision=4),
                dict(kind="config_ack", boot=1, revision=4, held=True, error="", release=False),
            ]
        )
        self.held = False
        self.flushed = False
        self.sent = False

    def snapshot(self):
        return list(self.events)

    @contextmanager
    def withhold(self, *fields):
        assert fields == ("config_ack",)
        self.held = True
        try:
            yield
        finally:
            self.held = False

    def move(self, area):
        self.next = area
        self.sent = False

    def read(self, name, **kwargs):
        self.events.append(dict(kind="read", label=name))

    def wait(self, callback, timeout=15):
        assert not callback(), "以前的回报不能使新配置通过"
        rev = 5 if self.held else 6
        self.events.append(dict(kind="config", room=self.next, boot=1, revision=rev))
        assert not callback(), "未确认不能通过"
        self.events.append(
            dict(
                kind="config_ack",
                boot=2 if self.reply == "boot" else 1,
                revision=rev + int(self.reply == "revision"),
                held=self.held and self.reply != "escaped",
                error="E" if self.reply == "error" else "",
                release=False,
            )
        )
        self.sent = True
        if not callback():
            raise TimeoutError("no matching receipt")

    def flush(self, release):
        assert self.sent and not self.held and release, "读取 HA 状态时，虚拟网关还没生成回执"
        self.flushed = True


class Timing(TestCase):
    def run_lab(self, gw):
        gw.owner = Mock()
        gw.owner.call.return_value = {"area_id": "书房"}
        with patch("tools.ha_gateway.ir_info", return_value=dict(gateways=[dict(room="主卧")])):
            normal(gw, gw, "主卧")

    def test_ready_off_can_arrive_before_config_ack(self):
        gw = Delayed()
        self.run_lab(gw)
        self.assertTrue(gw.flushed)

    def test_invalid_reply_stops_before_release(self):
        for reason in ("boot", "revision", "escaped", "error"):
            gw = Delayed(reason)
            with self.subTest(cause=reason), self.assertRaises(TimeoutError):
                self.run_lab(gw)
            self.assertFalse(gw.flushed)
