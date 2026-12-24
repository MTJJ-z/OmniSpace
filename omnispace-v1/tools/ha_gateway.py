"""Fresh HA Core, pinned integration sources and simulated CYD protocol. No external endpoints."""

from __future__ import annotations

import argparse
import json
import platform
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from .cyd_host import COMPONENT_SHA, FIRMWARE_SHA, HEADERS_SHA, SOURCES, SUBMODULE, build
from .isolated import disposable
from .virtual_gateway import DOMAIN, Gateway


def attach(gw, ha):
    core = gw.core
    core.setup_mqtt()
    area = ha.call("config/area_registry/create", name="主卧")
    flow = core.base + "/api/config/config_entries/flow"
    init = core.lab.post(flow, core._token, handler=DOMAIN)
    assert init["type"] == "form" and init["step_id"] == "user"
    endpoint = flow + "/" + init["flow_id"]
    print("config form", ha.version, flush=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(core.lab.post, endpoint, core._token, **gw.unit.bind(area["area_id"]))
        while not pending.done():
            gw.emit()
            wait([pending], timeout=0.7)
        result = pending.result()
        assert result["type"] == "create_entry", (result["type"], result.get("errors", {}))
    print("configured", flush=True)
    return area["area_id"]


def registry(ha, gw):
    prefix = gw.unit.gateway + "_"
    entries = ha.call("config/entity_registry/list")
    return {
        r["unique_id"][len(prefix) :]: r
        for r in entries
        if r["platform"] == DOMAIN and r["unique_id"].startswith(prefix)
    }


# Only these state fields pass from the read-only identity into the report.
ALLOW = {
    "online": "gateway_online",
    "ready": "control_ready",
    "result": "last_command_result",
    "status": "configuration_status",
    "led": "indicator",
    "capture": "component_ir.capture",
    "slot": "component_ir.library",
    "signal": "component_ir.signal",
    "firmware": "firmware",
    "transport": "transport",
}


class Observer:
    def __init__(self, gw, owner, reader, entries):
        self.gw = gw
        self.owner = owner
        self.reader = reader
        self.entries = entries
        self.ids = {k: entries[v]["entity_id"] for k, v in ALLOW.items()}
        devices = {r["device_id"] for r in entries.values()}
        assert len(entries) == 17 and len(devices) == 1 and None not in devices
        self.device = devices.pop()

    def matches(self, **expected):
        self.gw.check()
        values = {
            x["entity_id"]: x["state"]
            for x in self.reader.call("get_states")
            if x["entity_id"] in self.ids.values()
        }
        actual = {k: values.get(e) for k, e in self.ids.items()}
        return actual if expected.items() <= actual.items() else None

    def read(self, name, timeout=8, **expected):
        try:
            actual = self.gw.core.lab.wait(lambda: self.matches(**expected), timeout)
        except TimeoutError:
            raise RuntimeError((name, expected, self.matches())) from None
        rows = registry(self.owner, self.gw)
        assert set(rows) == set(self.entries)
        assert all(
            r["device_id"] == self.device and r["entity_id"] == self.entries[k]["entity_id"]
            for k, r in rows.items()
        )
        area = next(
            r["area_id"]
            for r in self.owner.call("config/device_registry/list")
            if r["id"] == self.device
        )
        title = next(
            r["name"] for r in self.owner.call("config/area_registry/list") if r["area_id"] == area
        )
        self.gw.note("read", label=name, states=actual, area=title, registry=len(rows))
        print(
            "PASS", name, title, *(actual[k] for k in ("online", "ready", "led", "result")), flush=True
        )
        return actual

    def move(self, area):
        self.owner.call("config/device_registry/update", device_id=self.device, area_id=area)
        self.gw.emit("state")


def ir_info(ha, name, **data):
    assert name in {"ir_gateways", "ir_search", "ir_inspect"}
    return ha.call(
        "call_service", domain=DOMAIN, service=name, service_data=data, return_response=True
    )["response"]


def inventory(gw, ha):
    [caps] = ir_info(ha, "ir_gateways")["gateways"]
    assert caps.pop("gateway_id") == gw.unit.gateway and caps["ready"] and caps["online"]
    assert caps["ir_raw_send"] and caps["ir_parsed_send"] and caps["room"] == "主卧"
    index = ir_info(ha, "ir_search", limit=1)
    [item] = index["profiles"]
    first = ir_info(ha, "ir_inspect", profile_id=item["id"])
    assert len(first["signals"]) == item["signal_count"] > 0
    assert index["total"] == int(index["source"]["profiles"])
    gw.note(
        "inventory",
        profiles=index["total"],
        signals=int(index["source"]["signals"]),
        first=len(first["signals"]),
        **caps,
    )
    print("PASS local IR search", index["total"], "profiles, no IR library output", flush=True)


def invoke(gw, ha, action="ir"):
    """Only the lab IR test vector, virtual LED or empty slot selection."""
    assert gw.core.gateway_lab and ha.version == "2026.12.2"
    domain, service = DOMAIN, "execute"
    data = dict(
        gateway_id=gw.unit.gateway,
        component_id="ir.signal",
        command_id="send_parsed",
        parameters=dict(protocol="NEC", address=0, command=0, bits=32),
    )
    if action != "ir":
        domain, service = "select", "select_option"
        assert action in {"green", "blue", "slot"}
        key = "component_ir.library" if action == "slot" else "indicator"
        target = registry(ha, gw)[key]["entity_id"]
        data = dict(entity_id=target, option="3" if action == "slot" else action)
    before = time.monotonic()
    result = "completed"
    try:
        ha.call("call_service", domain=domain, service=service, service_data=data)
    except ValueError as exc:
        message = exc.args[0].get("message", "")
        if "RESULT_UNKNOWN" in message:
            result = "unknown"
        elif "GATEWAY_NOT_READY" in message:
            result = "blocked"
        else:
            raise RuntimeError("实验服务异常 " + str(exc.args[0].get("code"))) from None
    elapsed = time.monotonic() - before
    gw.note("service", op=action, outcome=result, elapsed=round(elapsed, 6))
    if action != "slot":
        gw.barrier()
    return result, elapsed


def discover(gw, ha):
    def lookup():
        entries = registry(ha, gw)
        return entries if set(ALLOW.values()) <= set(entries) else None

    return gw.core.lab.wait(lookup, 8)


def count(gw, kind="cmd"):
    return sum(1 for e in gw.snapshot() if e["kind"] == kind)


def wait_for_config(gw, since, room, *, held=False):
    """The MQTT worker and the registry observer run on separate connections."""

    def matched():
        config = None
        for e in gw.snapshot()[since:]:
            if e["kind"] == "config":
                config = e
            elif (
                e["kind"] == "config_ack"
                and config
                and config["room"] == room
                and e["boot"] == config["boot"]
                and e["revision"] == config["revision"]
                and e["held"] is held
                and not e["release"]
                and not e["error"]
            ):
                return e
        return None

    try:
        return gw.core.lab.wait(matched, 8)
    except TimeoutError:
        raise TimeoutError(f"未等到本次发往{room}的对应配置回执") from None


@contextmanager
def paused_config(gw, room):
    with gw.withhold("config_ack"):
        since = len(gw.snapshot())
        yield
        wait_for_config(gw, since, room, held=True)
    gw.flush(release=True)


def paired_observer(gw, ha, reader):
    assert count(gw) == 0
    with paused_config(gw, "主卧"):
        gw.emit()
        entries = discover(gw, ha)
        obs = Observer(gw, ha, reader, entries)
        obs.read("waiting", online="on", ready="off", status="waiting", led="unavailable")
        assert invoke(gw, ha)[0] == "blocked" and count(gw) == 0
    obs.read(
        "ready",
        online="on",
        ready="on",
        status="ready",
        result="none",
        led="off",
        firmware="0.3.2",
        transport="lab_plain",
        capture="off",
        slot="1",
    )
    return obs


def start_lab(gw, ha, reader):
    obs = paired_observer(gw, ha, reader)
    inventory(gw, ha)
    assert count(gw) == 0
    assert invoke(gw, ha, "green")[0] == "completed"
    obs.read("led", led="green", result="output_level_only")
    assert gw.unit.calls == (1, 0) and count(gw) == 1
    assert invoke(gw, ha)[0] == "completed"
    obs.read("ir", ready="on", result="transmitted_only")
    assert gw.unit.calls == (1, 1) and count(gw) == 2
    return obs


def normal(gw, obs, area):
    study = obs.owner.call("config/area_registry/create", name="书房")
    with paused_config(gw, "书房"):
        obs.move(study["area_id"])
        obs.read("reconfiguring", online="on", ready="off", led="unavailable")
    obs.read("moved", ready="on", led="green")
    assert count(gw) == 2
    since = len(gw.snapshot())
    obs.move(area)
    wait_for_config(gw, since, "主卧")
    obs.read("returned", ready="on", led="green")
    assert ir_info(obs.owner, "ir_gateways")["gateways"][0]["room"] == "主卧"
    assert count(gw) == 2


def faults(gw, obs):
    with gw.withhold("ack", "state"):
        result, elapsed = invoke(gw, obs.owner)
        assert result == "unknown" and elapsed >= 5, (result, elapsed)
        obs.read("timeout", ready="on", result="RESULT_UNKNOWN")
        assert gw.unit.calls == (1, 2) and count(gw) == 3
    # Wait until HA consumed a newer live report on this same MQTT connection.
    release_and_observe(gw, obs)
    obs.read("late", online="on", result="RESULT_UNKNOWN")
    assert gw.unit.calls == (1, 2) and count(gw) == 3


def release_and_observe(gw, obs):
    # HA renders timestamp sensors at second precision. A newer packet can have
    # the same formatted last_report. Match the native boot clock instead.
    key = obs.entries["uptime"]["entity_id"]
    gw.flush(release=True)
    stamp = gw.emit()

    def reached():
        actual = next(s["state"] for s in obs.reader.call("get_states") if s["entity_id"] == key)
        return actual not in {"unknown", "unavailable"} and abs(float(actual) * 1000 - stamp) < 0.001

    gw.core.lab.wait(reached, 5)
    gw.note("observed", uptime_ms=stamp)


def boundaries(gw, obs, area):
    # Eleven three-byte characters exceed the 32-byte room field.
    invalid = obs.owner.call("config/area_registry/create", name="临" * 11)
    before = count(gw, "config")
    obs.move(invalid["area_id"])
    obs.read("invalid", ready="off", status="ROOM_TOO_LONG", led="unavailable")
    assert invoke(gw, obs.owner)[0] == "blocked"
    assert count(gw, "config") == before
    since = len(gw.snapshot())
    obs.move(area)
    wait_for_config(gw, since, "主卧")
    obs.read("corrected", ready="on", status="ready")
    assert count(gw, "config") > before
    assert count(gw) == 2


def interrupt(gw, obs):
    before = count(gw)
    with gw.withhold("ack"):
        with ThreadPoolExecutor(max_workers=1) as pool, closing(gw.core.client()) as actor:
            pending = pool.submit(invoke, gw, actor, "blue")
            gw.core.lab.wait(lambda: count(gw) == before + 1 and len(gw.dropped) == 1)
            gw.availability(False)
            result, elapsed = pending.result()
            assert result == "unknown" and elapsed < 5, (result, elapsed)
    obs.read("offline", online="off", ready="off", led="unavailable", result="RESULT_UNKNOWN")
    assert invoke(gw, obs.owner)[0] == "blocked"
    gw.availability(True)
    gw.emit()
    obs.read("online", online="on", ready="on", led="blue", result="RESULT_UNKNOWN")
    release_and_observe(gw, obs)
    obs.read("old_session", online="on", result="RESULT_UNKNOWN")
    assert count(gw) == before + 1 and gw.unit.calls == (2, 2)


def stale(gw, obs):
    baseline = count(gw)
    ref = next(e["t"] for e in reversed(gw.snapshot()) if e["kind"] == "hello")
    obs.read("stale", timeout=42, online="off", ready="off", led="unavailable", firmware="unavailable")
    last = gw.snapshot()[-1]
    assert last["t"] - ref >= 30 and last["states"]["result"] == "RESULT_UNKNOWN"
    assert invoke(gw, obs.owner)[0] == "blocked"
    gw.emit()
    obs.read("fresh", online="on", ready="on", led="blue", firmware="0.3.2")
    assert count(gw) == baseline and gw.unit.calls == (2, 2)


def broker_failure(gw, obs):
    baseline = count(gw)
    calls = gw.unit.calls
    with gw.withhold("ack", "state"):
        with ThreadPoolExecutor(max_workers=1) as pool, closing(gw.core.client()) as actor:
            pending = pool.submit(invoke, gw, actor, "slot")
            gw.core.lab.wait(lambda: count(gw) == baseline + 1 and len(gw.dropped) == 2)
            gw.note("broker_stop")
            with gw.core.broker_outage():
                result, elapsed = pending.result()
                assert result == "unknown" and elapsed < 5, (result, elapsed)
                assert not gw.subscribed.is_set()
                obs.read(
                    "broker_down",
                    online="off",
                    ready="off",
                    slot="unavailable",
                    result="RESULT_UNKNOWN",
                )
    gw.note("broker_start")
    assert gw.subscribed.wait(10)
    gw.flush(release=False)
    # Only new telemetry during discovery. The slot command is never submitted again.
    deadline = time.monotonic() + 55
    while not obs.matches(ready="on", slot="3") and time.monotonic() < deadline:
        gw.emit()
        try:
            gw.core.lab.wait(lambda: obs.matches(ready="on", slot="3"), 1.5)
        except TimeoutError:
            continue
    obs.read("broker_up", online="on", ready="on", slot="3", result="RESULT_UNKNOWN")
    assert gw.unit.calls == calls and count(gw) == baseline + 1


def reboot(gw, obs):
    baseline = count(gw)
    gw.reboot()
    with paused_config(gw, "主卧"):
        gw.emit()
        obs.read("booting", ready="off", online="on", led="unavailable")
    obs.read("booted", ready="on", led="off")
    assert count(gw) == baseline and gw.unit.calls == (0, 0)


def reconnect(gw, previous, open_reader):
    baseline = count(gw)
    gw.note("core_stop")

    def subscriptions():
        # RUNNING precedes async MQTT resubscription. This non-payload broker
        # entry proves that the new HA client actually subscribed to hello.
        return sum(
            line.endswith(" " + gw.prefix + "hello")
            for line in (gw.core.folder / "lab.log").read_text(errors="replace").splitlines()
        )

    before = subscriptions()
    assert before > 0
    # A retained packet published before subscription must not make control ready.
    gw.emit(retained=True)
    with gw.core.running() as ha, closing(open_reader()) as reader:
        assert ha.version == previous.owner.version
        obs = Observer(gw, ha, reader, previous.entries)
        gw.core.lab.wait(lambda: subscriptions() > before, 45)
        assert not ir_info(ha, "ir_gateways")["gateways"][0]["ready"]
        gw.note("subscribed")
        obs.read("retained", online="off", ready="off", led="unavailable", firmware="unavailable")
        gw.emit()
        obs.read("restored", online="on", ready="on", led="off", result="none", slot="1")
        assert ir_info(ha, "ir_gateways")["gateways"][0]["room"] == "主卧"
        assert count(gw) == baseline and gw.unit.calls == (0, 0)
    gw.barrier()


def run(binary, quick):
    with disposable("gateway") as core, ExitStack() as stack:
        try:
            with core.running() as ha:
                gw = stack.enter_context(closing(Gateway(core, binary)))
                area = attach(gw, ha)
                open_reader = core.new_reader(ha)
                with closing(open_reader()) as reader:
                    obs = start_lab(gw, ha, reader)
                    normal(gw, obs, area)
                    boundaries(gw, obs, area)
                    if not quick:
                        faults(gw, obs)
                        interrupt(gw, obs)
                        stale(gw, obs)
                    broker_failure(gw, obs)
                    reboot(gw, obs)
                version = ha.version
            if not quick:
                reconnect(gw, obs, open_reader)
            log = gw.snapshot()
        finally:
            print("Core components with logged errors", core.warnings(), flush=True)
        return dict(
            version=1,
            core=version,
            mode="quick" if quick else "full",
            events=log,
            loopback=core.loopback_checks,
            sources=dict(
                submodule=SUBMODULE,
                component=COMPONENT_SHA,
                firmware=FIRMWARE_SHA,
                arduino_json=HEADERS_SHA,
                compiled=list(SOURCES),
            ),
            python=platform.python_version(),
            observations="system-read-only",
            simulated=True,
            messages="local-mqtt, native driver pipe",
            physical=False,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--headers", type=Path, required=True)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("请指定新文件")
    if not __debug__:
        raise SystemExit("需要启用断言")
    with build(args.headers.resolve()) as path:
        report = run(path, args.quick)
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
