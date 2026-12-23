"""Run a disposable air demo on Linux or WSL. Add --verify for browser + headless checks."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RULE = HERE / "air.yaml"
MODEL = HERE / "air_model.json"
TEMP, HUM = "sensor.air_temperature", "sensor.air_humidity"
MIST, LAMP = "switch.air_mist", "light.qyzl_desk"
SPARE, STAGE = "sensor.spare_humidity", "sensor.air_stage"
RULE_ENTITY = "automation.qyzl_air"
ROOM = "room:living"


def bootstrap():
    if os.name == "nt":
        raise SystemExit(
            subprocess.call(
                ["wsl.exe", "-e", "python3", "examples/first_room/air_lab.py", *sys.argv[1:]],
                cwd=ROOT,
            )
        )
    lab_dir = Path(os.getenv("QYZL_LAB", Path.home() / "qyzl-core-1214"))
    python = lab_dir / "env/bin/python"
    if python.exists() and not os.getenv("VIRTUAL_ENV") and Path(sys.executable) != python:
        os.environ["PATH"] = f"{python.parent}:{os.environ['PATH']}"
        os.execv(python, [str(python), __file__, *sys.argv[1:]])
    broker = lab_dir / "broker"
    if broker.exists():
        os.environ["PATH"] = f"{broker}/usr/sbin:{os.environ['PATH']}"
        os.environ["LD_LIBRARY_PATH"] = (
            f"{broker}/usr/lib/x86_64-linux-gnu:{broker}/lib/x86_64-linux-gnu:"
            + os.getenv("LD_LIBRARY_PATH", "")
        )
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"


def identity(ha):
    ids = {
        e["entity_id"]: e["device_id"]
        for e in ha.call("config/entity_registry/list")
        if e["entity_id"] in (TEMP, HUM, MIST, LAMP, SPARE)
    }
    assert (
        len(ids) == 5
        and ids[TEMP] == ids[HUM]
        and len(set(ids.values())) == 4
        and all(ids.values())
    ), ids
    return ids


def configure(ha, base, token, broker, air):
    url = base + "/api/config/config_entries/flow"
    flow = lab.post(url, token, handler="mqtt")
    result = lab.post(
        url + "/" + flow["flow_id"],
        token,
        broker=lab.HOST,
        port=broker,
        protocol="3.1.1",
        other_settings={"set_ca_cert": "off", "set_client_cert": False, "transport": "tcp"},
    )
    assert result["type"] == "create_entry", result.get("errors")
    air.discover()
    air.extra()
    lab.wait(lambda: all(lab.state(ha, e) for e in (TEMP, HUM, MIST, LAMP, SPARE, STAGE)), 30)
    ids = identity(ha)
    auto = next(
        e
        for e in ha.call("config/entity_registry/list")
        if e["platform"] == "automation" and e["unique_id"] == "qyzl_air"
    )
    if auto["entity_id"] != RULE_ENTITY:
        ha.call(
            "config/entity_registry/update", entity_id=auto["entity_id"], new_entity_id=RULE_ENTITY
        )
    floor = ha.call("config/floor_registry/create", name="Main")
    area = ha.call("config/area_registry/create", name="Living", floor_id=floor["floor_id"])
    assert area["area_id"] == "living"
    model = json.loads(MODEL.read_bytes())
    for link in model["placements"]:
        entity = link["device_id"]
        device = ids[entity]
        link["device_id"] = device
        model["metadata"]["device_models"][device] = {
            HUM: "sensor",
            MIST: "humidifier",
            LAMP: "lamp",
        }[entity]
        ha.call("config/device_registry/update", device_id=device, area_id="living")
    ha.call(
        "config/area_registry/update",
        area_id="living",
        temperature_entity_id=TEMP,
        humidity_entity_id=HUM,
    )
    lab.jsonschema.validate(
        model, json.loads((lab.COMPONENT / "data/spatial-model.schema.json").read_bytes())
    )
    ha.replace(model)
    return model


def snapshot(ha, model):
    lab.await_state(ha, RULE_ENTITY, "on")
    lab.wait(
        lambda: all(
            (lab.state(ha, e) or {}).get("state") not in (None, "unknown", "unavailable")
            for e in (TEMP, HUM, MIST, LAMP, SPARE, STAGE)
        ),
        30,
    )
    ids = identity(ha)
    data = ha.get()
    assert data["model"] == model
    house = data["ha_snapshot"]["house"]
    room = house["rooms"][ROOM]
    assert (
        set(room["device_ids"])
        == set(model["metadata"]["device_models"])
        == {ids[HUM], ids[MIST], ids[LAMP]}
    )
    assert room["temperature_entity_id"] == TEMP and room["humidity_entity_id"] == HUM
    positions = {e: house["placements"][ids[e]]["room_position"] for e in (HUM, MIST, LAMP)}
    assert positions == {
        HUM: [-1.55, 0.85, -1.25],
        MIST: [1.35, 0, 0.45],
        LAMP: [-1.2, 0.65, 0.8],
    }, positions
    return dict(ids=ids, positions=positions, room=room, model=data["model"], query=ha.query(ROOM))


def windows_browser():
    return bool(shutil.which("wslpath") and shutil.which("node.exe"))


def browser(base, password, step):
    out = ROOT / "dist/air"
    out.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    values = dict(
        Q_URL=base,
        Q_USER="lab",
        Q_PASSWORD=password,
        Q_STEP=step,
        Q_OUT=(subprocess.check_output(["wslpath", "-w", str(out)], text=True).strip()
               if windows_browser() else str(out)),
    )
    env.update(values)
    if windows_browser():
        env["WSLENV"] = ":".join([*values, env.get("WSLENV", "")]).rstrip(":")
    print(f"Browser {step}", file=sys.stderr)
    subprocess.run(
        ["node.exe" if windows_browser() else "node", "tests/air_browser.cjs"],
        cwd=ROOT,
        env=env,
        stdout=sys.stderr,
        check=True,
        timeout=360,
    )


def headless(ha, air):
    def select(option):
        ha.call(
            "call_service",
            domain="select",
            service="select_option",
            target={"entity_id": "select.air_scenario"},
            service_data={"option": option},
        )
        lab.await_state(ha, "select.air_scenario", option)

    select("reset")
    lab.await_state(ha, STAGE, "ready")
    lab.await_state(ha, MIST, "off")
    lab.await_state(ha, HUM, 48)
    start = len(air.commands)
    reply = len(air.feedback)
    select("dry")
    samples = []
    traces = []
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        states = {
            s["entity_id"]: s for s in ha.call("get_states") if s["entity_id"] in (MIST, HUM, STAGE)
        }
        rh = states[HUM]
        mist = states[MIST]
        stage = states[STAGE]
        value = float(rh["state"])
        key = (value, mist["state"], stage["state"])
        if not samples or samples[-1]["state"] != key:
            samples.append(
                dict(
                    state=key,
                    humidity_at=rh["last_changed"],
                    switch_at=mist["last_changed"],
                    context=rh["context"]["id"],
                )
            )
        if stage["state"] == "done" and mist["state"] == "off":
            break
        time.sleep(0.1)
    else:
        raise TimeoutError(samples)
    commands = air.commands[start:]
    feedback = air.feedback[reply:]
    assert [c["payload"] for c in commands] == ["ON", "OFF"], commands
    # Scenario selection itself publishes a retained OFF baseline.
    assert [c["payload"] for c in feedback] == ["OFF", "ON", "OFF"], feedback
    values = [s["state"][0] for s in samples]
    assert values[0] == 48 and min(values) < 40 and values[-1] > 55
    assert any(s["state"][1] == "on" for s in samples)
    for a, b in zip(samples, samples[1:], strict=False):
        before, now = a["state"][0], b["state"][0]
        if now > before:
            assert a["state"][1] == "on" and b["humidity_at"] > feedback[1]["time"]
        if before >= 40 > now or before <= 55 < now:
            trace = lab.trace(ha, b["context"], "qyzl_air")
            event = trace["trace"]["trigger/0"][0]["changed_variables"]["trigger"]["event"]["data"]
            assert event["area_id"] == "living" and event["previous_percent"] == before
            assert event["observation"]["value"] == now and event["observation"]["entity_id"] == HUM
            params = trace["trace"]["action/0"][0]["result"]["params"]
            assert params["domain"] == "switch" and params["service"] == (
                "turn_on" if now < 40 else "turn_off"
            )
            assert MIST in params["target"]["entity_id"]
            traces.append(trace)
    assert len(traces) == 2
    for i, t in enumerate(traces):
        assert t["timestamp"]["start"] <= commands[i]["time"] < feedback[i + 1]["time"]
    query = ha.query(ROOM)
    assert query["observations"][HUM]["value"] == values[-1]
    return dict(
        samples=samples,
        traces=traces,
        commands=commands,
        feedback=feedback,
        history=stage["attributes"]["history"],
        query=query,
    )


def exercise(folder, broker, air, verify):
    port = lab.browser_port() if windows_browser() else lab.free_port()
    base = f"http://{lab.HOST}:{port}"
    (folder / "configuration.yaml").write_text(f"""homeassistant:
  name: 模拟客厅
  latitude: 0
  longitude: 0
  elevation: 0
  unit_system: metric
  time_zone: UTC
  country: CN
http:
  server_host: 127.0.0.1
  server_port: {port}
frontend:
automation: !include automations.yaml
quanyu_zhilian:
""")
    shutil.copy(RULE, folder / "automations.yaml")
    target = folder / "custom_components/quanyu_zhilian"
    shutil.copytree(lab.COMPONENT, target, ignore=shutil.ignore_patterns("__pycache__", "*.blend*"))
    cmd = [sys.executable, "-m", "homeassistant", "-c", str(folder), "--skip-pip"]
    password = secrets.token_hex(8)
    print("准备独立的 HA Core 和模拟设备…", file=sys.stderr)
    with lab.process(cmd, port, folder):
        lab.wait(lambda: lab.requests.get(base + "/api/onboarding", timeout=5).ok, 45)
        user = lab.post(
            base + "/api/onboarding/users",
            client_id=base + "/",
            name="Lab",
            username="lab",
            password=password,
            language="zh-Hans",
        )
        token = lab.authorize(base, user["auth_code"])
        with closing(lab.HA(base, token)) as ha:
            lab.wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
            model = configure(ha, base, token, broker, air)
    onboarding = folder / ".storage/onboarding"
    setup = json.loads(onboarding.read_bytes())
    setup["data"]["done"] = ["user", "core_config", "analytics", "integration"]
    onboarding.write_text(json.dumps(setup))
    report = {
        "sha256": {
            str(p.relative_to(ROOT)): lab.digest(p)
            for p in (
                RULE,
                MODEL,
                HERE / "air_lab.py",
                HERE / "air_sim.py",
                ROOT / "tests/air_browser.cjs",
            )
            if p.exists()
        }
    }
    report["integration_sha256"] = {
        str(p.relative_to(target)): lab.digest(p)
        for p in sorted(target.rglob("*"))
        if p.is_file() and p.suffix in (".js", ".py", ".css", ".html")
    }
    for step in ("first", "restart"):
        with lab.process(cmd, port, folder) as pid, closing(lab.HA(base, token)) as ha:
            lab.wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
            if ha.call("http/config")["pending"]:
                ha.call("http/config/promote")
            if windows_browser():
                lab.wait_windows(base)
            report["core"] = ha.version
            report[step] = dict(pid=pid, **snapshot(ha, model))
            if not verify:
                print(
                    f"隔离模拟客厅  {base}/quanyu-devices\n本次临时账号 lab   密码 {password}\n点击变干或故障场景体验，复位可重试。Ctrl+C 退出并清除临时数据。",
                    flush=True,
                )
                while True:
                    time.sleep(60)
            if step == "restart":
                for k in ("ids", "positions", "model"):
                    assert report[step][k] == report["first"][k]
                assert (
                    report[step]["query"]["observations"][HUM]["value"]
                    == report["closed"]["query"]["observations"][HUM]["value"]
                )
                lab.await_state(ha, MIST, "off")
                lab.await_state(ha, STAGE, "done")
            command_index, feedback_index = len(air.commands), len(air.feedback)
            # Keep simulated minutes (and every assertion) fixed. Software
            # rendering can take longer than the one-second default interval.
            air.seconds_per_minute = int(os.getenv("Q_BROWSER_SECOND", "1"))
            if not 1 <= air.seconds_per_minute <= 3:
                raise ValueError("Q_BROWSER_SECOND must be an integer from 1 to 3")
            report[step]["seconds_per_minute"] = air.seconds_per_minute
            browser(base, password, step)
            air.seconds_per_minute = 1
            report[step]["browser_commands"] = air.commands[command_index:]
            report[step]["browser_feedback"] = air.feedback[feedback_index:]
            if step == "first":
                assert [(c["topic"], c["payload"]) for c in report[step]["browser_commands"]] == [
                    ("lab/lamp/set", "ON"),
                    ("lab/lamp/set", "OFF"),
                    ("lab/air_mist/set", "ON"),
                    ("lab/air_mist/set", "OFF"),
                    ("lab/air_mist/set", "ON"),
                    ("lab/air_mist/set", "ON"),
                ], report[step]["browser_commands"]
                print("浏览器已退出，独立触发 reset → dry", file=sys.stderr)
                with closing(lab.HA(base, token)) as backend:
                    report["closed"] = headless(backend, air)
            else:
                assert not report[step]["browser_commands"]
            for entity, identifier in report[step]["ids"].items():
                assert identifier in {
                    card["id"]
                    for card in json.loads((ROOT / "dist/air" / (step + ".json")).read_bytes())[
                        "cards"
                    ]
                }, entity
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Run without -O")
    with tempfile.TemporaryDirectory(prefix="quanyu-air-") as temp:
        folder = Path(temp)
        broker = lab.free_port()
        (folder / "mosquitto.conf").write_text(
            f"listener {broker} {lab.HOST}\nallow_anonymous true\npersistence false\n"
        )
        try:
            with (
                lab.process(["mosquitto", "-c", "mosquitto.conf"], broker, folder),
                closing(Air(broker)) as air,
            ):
                exercise(folder, broker, air, args.verify)
        except Exception:
            print((folder / "lab.log").read_text()[-2400:], file=sys.stderr)
            raise


if __name__ == "__main__":
    bootstrap()
    import verify_core as lab
    from air_sim import Air

    try:
        main()
    except KeyboardInterrupt:
        print("已退出模拟客厅。", file=sys.stderr)
