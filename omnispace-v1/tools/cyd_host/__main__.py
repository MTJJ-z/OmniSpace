"""Compile and check the hardware-free adapter independently of HA and MQTT."""

import argparse
import json
from contextlib import closing
from pathlib import Path

from . import COMPONENT, COMPONENT_SHA, Unit, build, check_sources


def check(unit):
    [(channel, raw)] = unit.exchange("hello")
    state = json.loads(raw)
    assert channel == "hello" and state["firmware"] == "0.3.2"
    assert state["indicator"] == "off" and state["config_revision"] == 0
    assert len(state["components"]) == 3 and not state["controller_online"]
    ids = {c["id"] for c in state["components"]}
    assert ids == {"ir.capture", "ir.library", "ir.signal"}
    print("hello", len(raw), "bytes", sorted(ids))
    envelope = unit.bind("lab")
    envelope.pop("area_id")
    envelope.update(schema=state["schema"], boot_id=unit.boot, session_id="test-session")

    def send(kind, **fields):
        msg = json.dumps(envelope | fields, ensure_ascii=False, allow_nan=False)
        return [(k, json.loads(data)) for k, data in unit.exchange(kind, msg.encode())]

    assert not send("controller", sequence=1)
    [(event, ack)] = send("config", config_revision=1, room="主卧")
    assert event == "config_ack" and not ack["error_code"] and not ack["persisted"]
    led = dict(
        command_id="led",
        config_revision=1,
        command_seq=1,
        target="onboard.rgb",
        action="set_indicator",
        parameters={"color": "green"},
    )
    [(event, ack), (tab, state)] = send("cmd", **led)
    assert (event, tab) == ("ack", "state") and ack["result"] == "executed"
    assert state["indicator"] == "green" and state["room"] == "主卧"
    assert unit.calls == (1, 0)
    ir = dict(
        command_id="ir",
        config_revision=1,
        command_seq=2,
        target="ir.signal",
        action="ir.send_parsed",
        parameters=dict(protocol="NEC", bits=32, address=0, command=0),
    )
    [(event, ack), (tab, state)] = send("cmd", **ir)
    assert (event, tab) == ("ack", "state") and ack["confidence"] == "transmitted_only"
    assert state["last_result"].endswith("device state unknown")
    assert unit.calls == (1, 1)
    # Emulate a duplicate packet in memory only, without republishing through MQTT.
    for previous in (led, ir):
        [(event, duplicate)] = send("cmd", **previous)
        assert event == "ack" and duplicate["result"] == "executed"
        assert unit.calls == (1, 1)
    print("PASS RGB, IR stub, session duplicate delivery, zero repeated calls")
    previous = unit.boot
    unit.restart()
    [(channel, raw)] = unit.exchange("state")
    state = json.loads(raw)
    assert channel == "state" and state["boot_id"] != previous
    assert state["room"] == "Unassigned" and not state["controller_online"]
    assert unit.calls == (0, 0)
    print("PASS new boot, no command replay")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--headers", required=True, type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("需要启用断言")
    check_sources(COMPONENT, COMPONENT_SHA)
    with build(args.headers.resolve()) as binary, closing(Unit(binary)) as unit:
        check(unit)
