"""End-to-end exercise in fresh loopback HA and Mosquitto processes. No existing config."""

import copy
import hashlib
import json
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import paho.mqtt.client as mqtt
import requests
from house_cli import HA

HERE = Path(__file__).resolve().parent
COMPONENT = HERE.parents[1] / "custom_components/quanyu_zhilian"
HOST = "127.0.0.1"
A, B, LAMP = "sensor.qyzl_a", "sensor.qyzl_b", "light.qyzl_desk"
RULE = HERE / "automations.yaml"
REPORT = {}


def wait(check, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.1)
    raise TimeoutError(check)


def free_port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def browser_port():
    """Check both Windows and WSL without touching live servers or firewall rules."""
    for _ in range(30):
        port = 10000 + secrets.randbelow(20001)
        with socket.socket() as sock:
            try:
                sock.bind((HOST, port))
            except OSError:
                continue
        probe = subprocess.run(
            [
                "node.exe",
                "-e",
                """
            const s=require("node:net").createServer();
            s.on("error",err=>{
              if(!["EACCES","EADDRINUSE"].includes(err.code))throw err;
              process.exitCode=2;
            });
            s.listen(+process.argv[1],"127.0.0.1",()=>s.close());
            """,
                str(port),
            ],
            timeout=5,
        )
        if probe.returncode == 0:
            return port
        if probe.returncode != 2:
            probe.check_returncode()
    raise RuntimeError("No shared Windows and WSL loopback port available")


@contextmanager
def process(args, port, folder):
    with (folder / "lab.log").open("a") as log:
        proc = subprocess.Popen(args, cwd=folder, stdout=log, stderr=log)
        try:

            def ready():
                if proc.poll() is not None:
                    raise RuntimeError(f"{args[0]} exited {proc.returncode}")
                with socket.socket() as sock:
                    return sock.connect_ex((HOST, port)) == 0

            wait(ready, 90)
            yield proc.pid
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(30)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise


def post(url, token=None, **data):
    headers = {"Authorization": "Bearer " + token} if token else {}
    r = requests.post(url, headers=headers, json=data, timeout=30)
    r.raise_for_status()
    return r.json()


def authorize(base, code):
    r = requests.post(
        base + "/auth/token",
        timeout=10,
        data={
            "client_id": base + "/",
            "grant_type": "authorization_code",
            "code": code,
        },
    )
    r.raise_for_status()
    return r.json()["access_token"]


def check_guest(ha, base, model, username="reader"):
    user = ha.call("config/auth/create", name="Reader", group_ids=["system-users"])["user"]
    password = secrets.token_hex(16)
    ha.call(
        "config/auth_provider/homeassistant/create",
        user_id=user["id"],
        username=username,
        password=password,
    )
    login = base + "/auth/login_flow"
    flow = post(
        login,
        client_id=base + "/",
        handler=["homeassistant", None],
        redirect_uri=base + "/?auth_callback=1",
    )
    result = post(
        login + "/" + flow["flow_id"], client_id=base + "/", username=username, password=password
    )
    errors = []
    with closing(HA(base, authorize(base, result["result"]))) as guest:
        for call in (guest.get, lambda: guest.replace(model), lambda: guest.query("room:study")):
            try:
                call()
            except ValueError as exc:
                errors.append(exc.args[0]["code"])
    assert errors == ["unauthorized"] * 3, errors
    return errors


class Devices:
    def __init__(self, port):
        self.commands = []
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_message = self.received
        self.client.connect(HOST, port)
        self.client.subscribe("lab/lamp/set")
        if "--relation" in sys.argv:
            self.client.subscribe("lab/second/set")
        self.client.loop_start()

    def received(self, client, data, msg):
        self.commands.append(
            {"topic": msg.topic, "payload": msg.payload.decode(), "time": datetime.now(UTC).isoformat()}
        )

    def send(self, topic, value):
        info = self.client.publish(topic, value, qos=1, retain=True)
        info.wait_for_publish(5)
        assert info.is_published()

    def discover(self):
        for entity in (A, B, LAMP):
            domain, short = entity.split(".")
            config = {
                "unique_id": short,
                "default_entity_id": entity,
                "name": short,
                "device": {"identifiers": [short], "name": short},
                "state_topic": "lab/" + short,
            }
            if entity == LAMP:
                config["command_topic"] = "lab/lamp/set"
                self.send(config["state_topic"], "OFF")
            else:
                config.update(
                    device_class="temperature",
                    unit_of_measurement="°C",
                    availability_topic="lab/" + short + "/availability",
                )
                self.send(config["availability_topic"], "online")
            self.send(f"homeassistant/{domain}/{short}/config", json.dumps(config))

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()


def state(ha, entity):
    return next((s for s in ha.call("get_states") if s["entity_id"] == entity), None)


def await_state(ha, entity, value):
    def matches():
        s = state(ha, entity)
        if s and (
            s["state"] == value
            or isinstance(value, int)
            and s["state"] in {str(value), f"{value}.0"}
        ):
            return s
        return None

    return wait(matches)


def house(ha):
    return ha.get()["ha_snapshot"]["house"]


def room(data):
    return data["rooms"]["room:study"]


def temperature(ha, source):
    data = house(ha)
    assert room(data)["temperature_entity_id"] == source
    ref = data["observations"][source]
    assert any(source in d["temperature_entity_ids"] for d in data["devices"].values())
    return ref


def select(ha, source):
    ha.call("config/area_registry/update", area_id="study", temperature_entity_id=source)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reject(ha, model, path):
    initial = digest(path)
    try:
        ha.replace(model)
    except ValueError as exc:
        assert exc.args[0]["code"] == "invalid_model", exc
        assert initial == digest(path)
        return exc.args[0]
    raise AssertionError("invalid model accepted")


def configure(ha, base, token, broker, devices, path):
    flow_url = base + "/api/config/config_entries/flow"
    flow = post(flow_url, token, handler="mqtt")
    result = post(
        flow_url + "/" + flow["flow_id"],
        token,
        broker=HOST,
        port=broker,
        protocol="3.1.1",
        other_settings={"set_ca_cert": "off", "set_client_cert": False, "transport": "tcp"},
    )
    assert result["type"] == "create_entry", result.get("errors")
    devices.discover()
    wait(lambda: all(state(ha, e) for e in (A, B, LAMP)), 30)
    floor = ha.call("config/floor_registry/create", name="Main")
    area = ha.call("config/area_registry/create", name="Study", floor_id=floor["floor_id"])
    assert area["area_id"] == "study"
    ids = {
        e["entity_id"]: e["device_id"]
        for e in ha.call("config/entity_registry/list")
        if e["entity_id"] in (A, B, LAMP)
    }
    assert len(set(ids.values())) == 3
    for device in ids.values():
        ha.call("config/device_registry/update", device_id=device, area_id="study")
    select(ha, A)
    model = json.loads((HERE / "model.json").read_text())
    link = model["placements"][0]
    link["device_id"] = ids[LAMP]
    jsonschema.validate(
        model, json.loads((COMPONENT / "data/spatial-model.schema.json").read_text())
    )
    ha.replace(model)
    data = house(ha)
    assert set(room(data)["device_ids"]) == set(ids.values())
    assert room(data)["item_ids"] == ["desk"]
    assert data["placements"][ids[LAMP]]["room_position"] == [-0.5, 0.75, -0.2]
    assert not temperature(ha, A)["available"]
    REPORT["A"] = {"model": copy.deepcopy(model), "house": data}
    print("A OK", file=sys.stderr)
    model["items"][0].update(position=[0.5, 0, 0.5], name="New desk")
    ha.call("config/device_registry/update", device_id=ids[LAMP], name_by_user="New lamp")
    ha.replace(model)
    failures = [
        reject(ha, model | {"placements": [link | patch]}, path)
        for patch in ({"on_item_id": "missing"}, {"device_id": "unknown"})
    ]
    other = ha.call("config/area_registry/create", name="Temporary")
    ha.call("config/device_registry/update", device_id=ids[LAMP], area_id=other["area_id"])
    stale = house(ha)["placements"][ids[LAMP]]
    assert not stale["valid"] and stale["room_position"] is None
    failures.append(reject(ha, model, path))
    ha.call("config/device_registry/update", device_id=ids[LAMP], area_id="study")
    ha.call("config/area_registry/delete", area_id=other["area_id"])
    assert ha.get()["model"] == model
    REPORT["B"] = {"invalid": failures, "cross_area_lamp": stale, "store_sha256": digest(path)}
    return model, ids[LAMP]


def trace(ha, context_id, rule_id="qyzl_study_warm"):
    target = {"domain": "automation", "item_id": rule_id}
    rows = ha.call("trace/list", **target)
    records = [ha.call("trace/get", **target, run_id=row["run_id"]) for row in rows]
    matches = [r for r in records if r["context"]["parent_id"] == context_id]
    assert len(matches) == 1, (context_id, rows)
    record = matches[0]
    if rule_id != "qyzl_table_warm":
        assert record["last_step"] == "action/0", record["last_step"]
    return {k: record[k] for k in ("run_id", "context", "timestamp", "last_step", "trace")}


def crossing(base, token, devices, source):
    topic = "lab/" + source.split(".")[1]
    n = len(devices.commands)
    with closing(HA(base, token)) as ha:
        devices.send(topic, "24")
        await_state(ha, source, 24)
        assert temperature(ha, source)["value"] == 24
        await_state(ha, LAMP, "off")
    # No HA WebSocket, REST request, browser or panel while crossing.
    devices.send(topic, "28")
    wait(lambda: len(devices.commands) > n)
    with closing(HA(base, token)) as ha:
        before = state(ha, LAMP)
        assert before["state"] == "off"
        devices.send("lab/qyzl_desk", "ON")
        after = await_state(ha, LAMP, "on")
        obs = temperature(ha, source)
        record = trace(ha, obs["context_id"])
        event = record["trace"]["trigger/0"][0]["changed_variables"]["trigger"]["event"]
        assert event["data"]["observation"] == obs and obs["value"] == 28
        assert event["context"]["id"] == obs["context_id"]
        assert record["context"]["parent_id"] == obs["context_id"]
        assert len(devices.commands) == n + 1 and devices.commands[-1]["payload"] == "ON"
        params = record["trace"]["action/0"][0]["result"]["params"]
        assert params["service"] == "turn_on" and params["target"]["entity_id"] == [LAMP]
        return {
            "source": obs,
            "trace": record,
            "mqtt_command": devices.commands[-1],
            "before_feedback": before,
            "feedback": after,
        }


def wait_windows(base):
    # WSL can accept local WS requests before the Windows loopback relay is ready.
    subprocess.run(
        [
            "node.exe",
            "-e",
            """
          (async () => {
            for(let i=0;i<40;i++){
              try {
                const res=await fetch(process.argv[1],{signal:AbortSignal.timeout(1000)});
                // Fully onboarded HA omits its onboarding route.
                if(res.status===404) {
                  const ui=await fetch(new URL("/quanyu-space-twin",process.argv[1]));
                  if(ui.ok) return;
                }
                if(!res.ok) throw Error("Unexpected HA HTTP status "+res.status);
                return;
              } catch (err) {
                if(err.cause?.code!=="ECONNREFUSED") throw err;
              }
              await new Promise(resolve=>setTimeout(resolve,250));
            }
            throw Error("Windows loopback unavailable");
          })();
        """,
            base + "/api/onboarding",
        ],
        check=True,
        timeout=55,
    )


def exercise(folder, broker, port, devices):
    base = f"http://{HOST}:{port}"
    config = folder / "configuration.yaml"
    config.write_text(f"""homeassistant:
  name: First Room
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
    shutil.copy(RULE, folder)
    shutil.copytree(
        COMPONENT,
        folder / "custom_components/quanyu_zhilian",
        ignore=shutil.ignore_patterns("__pycache__", "*.blend*", "*.glb"),
    )
    if "--ui" in sys.argv:
        asset = "frontend/spatial/assets/mercado-type-a-p1-r4.glb"
        shutil.copy(COMPONENT / asset, folder / "custom_components/quanyu_zhilian" / asset)
    path = folder / ".storage/quanyu_zhilian.spatial_model"
    cmd = [sys.executable, "-m", "homeassistant", "-c", str(folder), "--skip-pip"]
    with process(cmd, port, folder) as pid:
        wait(lambda: requests.get(base + "/api/onboarding", timeout=5).ok, 45)
        password = secrets.token_hex(16)
        user = post(
            base + "/api/onboarding/users",
            client_id=base + "/",
            name="Lab",
            username="lab",
            password=password,
            language="en",
        )
        token = authorize(base, user["auth_code"])
        with closing(HA(base, token)) as ha:
            REPORT["environment"] = {
                "core": ha.version,
                "python": sys.version,
                "pid": pid,
                "rule_sha256": digest(RULE),
                "integration": {f.name: digest(f) for f in sorted(COMPONENT.glob("*.py"))},
            }
            wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
            ha.get()
            model, lamp_id = configure(ha, base, token, broker, devices, path)
    if "--relation" in sys.argv:
        from relation_lab import verify_relation

        verify_relation(folder, base, token, devices, cmd, port, lamp_id, sys.modules[__name__])
        return
    with process(cmd, port, folder) as pid:
        with closing(HA(base, token)) as ha:
            wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
            await_state(ha, LAMP, "off")
            assert ha.get()["model"] == model
            data = house(ha)
            assert data["placements"][lamp_id]["room_position"] == [1.0, 0.75, 0.3]
            assert data["devices"][lamp_id]["name"] == "New lamp"
            assert room(data)["temperature_entity_id"] == A
            assert digest(path) == REPORT["B"]["store_sha256"]
            REPORT["B"].update(pid=pid, model=model, house=data)
            print("B OK", file=sys.stderr)
        REPORT["C"] = crossing(base, token, devices, A)
        print("C OK", file=sys.stderr)
        with closing(HA(base, token)) as ha:
            devices.send("lab/qyzl_desk", "OFF")
            await_state(ha, LAMP, "off")
            devices.send("lab/qyzl_a", "23")
            await_state(ha, A, 23)
            devices.send("lab/qyzl_a/availability", "offline")
            await_state(ha, A, "unavailable")
            missing = temperature(ha, A)
            assert missing["value"] is None and not missing["available"]
            assert room(house(ha))["item_ids"] == ["desk"]
            devices.send("lab/qyzl_a", "30")
            devices.send("lab/qyzl_a/availability", "online")
            await_state(ha, A, 30)
            recovered = temperature(ha, A)
            assert recovered["value"] == 30
            devices.send("lab/qyzl_a", "22")
            await_state(ha, A, 22)
            select(ha, None)
            assert room(house(ha))["temperature_entity_id"] is None
            devices.send("lab/qyzl_b", "29")
            await_state(ha, B, 29)
            select(ha, B)
            switched_high = temperature(ha, B)
            assert switched_high["value"] == 29
            devices.send("lab/qyzl_b", "21")
            await_state(ha, B, 21)
            for _ in range(2):
                ha.replace(model)
                ha.call("call_service", domain="automation", service="reload")
            devices.send("lab/qyzl_a", "31")
            await_state(ha, A, 31)
            switched = temperature(ha, B)
            assert switched["value"] == 21
            time.sleep(0.5)
            assert len(devices.commands) == 1 and state(ha, LAMP)["state"] == "off"
            REPORT["D"] = {
                "offline": missing,
                "recovered": recovered,
                "selected_above_threshold": switched_high,
                "after_switch": switched,
                "old_source": house(ha)["observations"][A],
                "commands_during_fault_and_switch": len(devices.commands) - 1,
            }
        REPORT["D"]["new_crossing"] = crossing(base, token, devices, B)
        assert len(devices.commands) == 2
        assert REPORT["environment"]["rule_sha256"] == digest(folder / RULE.name)
        REPORT["D"]["all_commands"] = devices.commands.copy()
        print("D OK", file=sys.stderr)
        with closing(HA(base, token)) as ha:
            REPORT["E"] = {"guest_get_set": check_guest(ha, base, model)}
            for filename in ("spatial-model.fixture.json", "residential-approval.fixture.json"):
                old = json.loads((COMPONENT / "data" / filename).read_text())
                ha.replace(old)
                err = reject(ha, old | {"schema_version": "unsupported"}, path)
                assert ha.get()["model"] == old
                REPORT["E"][filename] = {
                    "objects": len(old["objects"]),
                    "spaces": len(old["spaces"]),
                    "source_sha256": digest(COMPONENT / "data" / filename),
                    "invalid": err,
                    "store_sha256": digest(path),
                }
            ha.call("call_service", domain="light", service="turn_off", target={"entity_id": LAMP})
            wait(lambda: len(devices.commands) == 3)
            assert devices.commands[-1]["payload"] == "OFF"
            assert state(ha, LAMP)["state"] == "on"
            devices.send("lab/qyzl_desk", "OFF")
            REPORT["E"]["native_light"] = {
                "command": devices.commands[-1],
                "feedback": await_state(ha, LAMP, "off"),
            }
            ha.replace(model)
            assert ha.get()["model"] == model
        print("E OK", file=sys.stderr)
        if "--two" not in sys.argv:
            return
        with closing(HA(base, token)) as ha:
            two, expected = verify_two(ha, path, devices, lamp_id, base)
    if "--ui" in sys.argv:
        # Skip optional external integration setup in this disposable lab.
        onboarding = folder / ".storage/onboarding"
        setup = json.loads(onboarding.read_text())
        setup["data"]["done"] = ["user", "core_config", "analytics", "integration"]
        onboarding.write_text(json.dumps(setup))
    with process(cmd, port, folder) as pid, closing(HA(base, token)) as ha:
        wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
        await_state(ha, B, 21)
        assert ha.get()["model"] == two
        assert house(ha)["nodes"] == expected
        REPORT["H"].update(restart_pid=pid, reloaded=house(ha)["nodes"])
        REPORT["J"] = {
            "guest_get_set": check_guest(ha, base, two, "second"),
            "commands": devices.commands.copy(),
        }
        assert len(devices.commands) == 3
        print("F-J OK", file=sys.stderr)
        if "--ui" not in sys.argv:
            return
        if ha.call("http/config")["pending"]:
            ha.call("http/config/promote")

        wait_windows(base)

        def browser(action):
            run = subprocess.run(
                ["node.exe", "tests/house_browser.cjs", base, action],
                input=password,
                text=True,
                stdout=subprocess.PIPE,
                check=True,
                timeout=100,
            )
            return json.loads(run.stdout)

        REPORT["UI"] = {
            "sources": {
                f.name: digest(f)
                for f in (COMPONENT / "frontend/spatial").glob("*.*")
                if f.suffix in (".js", ".css")
            }
        }
        ui = REPORT["UI"]
        ui["edit"] = browser("edit")
        saved = ha.get()["model"]
        assert saved["items"][0]["position"] == [0.4, 0, 0.5]
        assert house(ha)["nodes"]["ha/" + lamp_id]["position"] == [0.9, 0.75, 0.3]
        try:
            ha.call("quanyu_zhilian/spatial_model/set", model=two, expected=two)
        except ValueError as exc:
            ui["stale_write"] = exc.args[0]
        else:
            raise AssertionError("stale write accepted")
        devices.send("lab/qyzl_b/availability", "offline")
        await_state(ha, B, "unavailable")
        ui["missing"] = browser("missing")
        if "--attach" in sys.argv:
            REPORT["attachment"] = browser("attachment")
            saved = ha.get()["model"]
        devices.send("lab/qyzl_b/availability", "online")
        await_state(ha, B, 21)
    with process(cmd, port, folder) as pid, closing(HA(base, token)) as ha:
        wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
        await_state(ha, B, 21)
        assert ha.get()["model"] == saved
        if "--attach" in sys.argv:
            assert house(ha)["nodes"]["ha/" + lamp_id] == REPORT["attachment"]["attached"]
        wait_windows(base)
        ui["restart"] = browser("restart")
        ui["pid"] = pid
        assert len(devices.commands) == 4 and devices.commands[-1]["payload"] == "ON"
        devices.send("lab/qyzl_desk", "ON")
        ui["feedback"] = await_state(ha, LAMP, "on")
        ha.replace(json.loads((COMPONENT / "data/residential-approval.fixture.json").read_text()))
        ui["residential"] = browser("residential")
        raw = ha.get()
        assert raw["model"] == json.loads(
            (COMPONENT / "data/residential-approval.fixture.json").read_text()
        )
        plan = raw["model"]["metadata"]["plan_geometry"]
        nodes = raw["ha_snapshot"]["house"]["nodes"]
        refs = {k: v for k, v in nodes.items() if v.get("reference")}
        assert len(refs) == 64
        for item in plan["furniture_reference"]:
            n = refs[item["id"]]
            assert n["position"] == item["center_world"] and n["yaw"] == item["rotation_y"]
            assert n["size"] == item["size_m"] and n["ha"] is None
        for wall in plan["walls"]:
            n = refs[wall["id"]]
            assert n["room_ids"] == wall["space_ids"]
            assert n["position"][::2] == [
                (a + b) / 2 for a, b in zip(wall["start"], wall["end"], strict=True)
            ]
        for opening in plan["openings"] + plan["windows"]:
            n = refs[opening["id"]]
            assert n["wall_id"] == opening["wall"]
            assert n["position"][::2] == [
                sum(p[i] for p in opening["endpoints"]) / 2 for i in (0, 2)
            ]
        for k, v in refs.items():
            assert all(k in nodes[r]["members"] for r in v["room_ids"])
        assert nodes["room:hall"]["connected"] == [
            "room:bath1",
            "room:bed2",
            "room:bed3",
            "room:master",
        ]
        assert (
            nodes["D1"]["room_ids"] == ["room:kitchen"] and not nodes["room:kitchen"]["connected"]
        )
        assert "room:bed3" not in nodes["room:bed3"]["connected"]
        route = ha.query("room:bed3", 3, kind="door")
        assert route["paths"]["room:balcony"] == [
            "room:bed3",
            "room:hall",
            "room:master",
            "room:balcony",
        ]
        assert "room:balcony" not in ha.query("room:bed3", 2)["paths"]
        assert set(ha.query("room:living", kind="sofa")["nodes"]) == {"furniture:living-sofa"}
        REPORT["query"]["residential"] = route
        REPORT["reference"] = {"nodes": nodes, "original_preserved": True}
        ha.replace(saved)
        assert ha.get()["model"] == saved
        print("UI OK", file=sys.stderr)
        if "--observe" in sys.argv:
            verify_observations(ha, devices, browser, folder, saved, path)
            print("OBS OK", file=sys.stderr)
        if "--mercado" not in sys.argv:
            return
        original = json.loads((COMPONENT / "data/residential-approval.fixture.json").read_text())
        devices.send("lab/qyzl_b", "21")
        await_state(ha, B, 21)
        await_state(ha, A, 23)
        await_state(ha, LAMP, "off")
        areas = {r["area_id"] for r in ha.call("config/area_registry/list")}
        registry = {r["id"]: r["area_id"] for r in ha.call("config/device_registry/list")}
        ha.replace(original)
        assert ha.get()["model"] == original

        def mercado(action):
            run = subprocess.run(
                ["node.exe", "tests/mercado_browser.cjs", base, action, lamp_id],
                input=password,
                text=True,
                stdout=subprocess.PIPE,
                check=True,
                timeout=200,
            )
            return json.loads(run.stdout)

        table, living, lamp = "furniture:living-table", "room:living", "ha/" + lamp_id
        report = REPORT["mercado"] = {"commands": [], "pid": pid}
        with tempfile.TemporaryDirectory(dir="dist") as sync, ThreadPoolExecutor(1) as pool:
            future = pool.submit(mercado, Path(sync).name)

            def stage(name):
                def ready():
                    if future.done():
                        future.result()
                        raise AssertionError(f"Browser exited before {name}")
                    return (Path(sync) / name).exists()

                wait(ready, 65)

            def resume(name):
                (Path(sync) / (name + ".ok")).touch()

            stage("created")
            raw = ha.get()
            editable = raw["model"]
            assert editable["model_id"] == "quanyu.mercado.editable"
            assert raw["original_model"] == original
            assert editable["metadata"]["plan_geometry"] == plan
            assert len(editable["items"]) == 24
            created = raw["ha_snapshot"]["house"]["nodes"]
            assert all(not n.get("ha", {}).get("area_id") for n in editable["spaces"])
            assert not any(k.startswith("ha/") for k in created)
            for space in original["spaces"]:
                current = next(s for s in editable["spaces"] if s["id"] == space["id"])
                for field in ("size", "transform"):
                    assert current[field] == space[field]
            for key, old_node in refs.items():
                node = created[key]
                if old_node["type"] == "item" or key.startswith("furniture:"):
                    origin = created[node["frame"]]["position"]
                    assert node["room_ids"] == old_node["room_ids"]
                    assert node["size"] == old_node["size"]
                    assert abs(node["yaw"] - old_node["yaw"]) < 1e-6
                    world = [a + b for a, b in zip(origin, node["position"], strict=True)]
                    assert (
                        max(abs(a - b) for a, b in zip(world, old_node["position"], strict=True))
                        < 1e-6
                    )
                else:
                    for field in ("type", "room_ids", "position", "size", "yaw", "wall_id"):
                        assert node.get(field) == old_node.get(field), (key, field)
            report["K"] = dict(
                nodes={k: created[k] for k in refs},
                original_equal=True,
                plan_equal=True,
                areas=sorted(areas),
            )
            resume("created")
            stage("unbound")
            detached = ha.query(living)
            assert not detached["nodes"][living]["temperature_entity_id"]
            assert not detached["observations"] and lamp not in detached["nodes"]
            assert state(ha, LAMP)["state"] == "off" and float(state(ha, A)["state"]) == 23
            assert {
                r["id"]: r["area_id"] for r in ha.call("config/device_registry/list")
            } == registry
            report["unbound"] = detached
            resume("unbound")
            for name, previous_value, feedback in (("plan", "OFF", "on"), ("scene", "ON", "off")):
                # The lamp starts off. Only publish feedback after the actual MQTT command.
                stage(name)
                payload = "ON" if name == "plan" else "OFF"
                count = 7 if name == "plan" else 8
                wait(lambda count=count: len(devices.commands) >= count)
                assert len(devices.commands) == count and devices.commands[-1]["payload"] == payload
                previous = state(ha, LAMP)["state"]
                assert previous == previous_value.lower()
                devices.send("lab/qyzl_desk", payload)
                report["commands"].append(
                    dict(
                        view=name,
                        command=devices.commands[-1],
                        before=previous,
                        feedback=await_state(ha, LAMP, feedback),
                    )
                )
                resume(name)
            stage("switch")
            select(ha, B)
            devices.send("lab/qyzl_a", "24")
            await_state(ha, A, 24)
            resume("switch")
            report["browser"] = future.result()
        assert {r["area_id"] for r in ha.call("config/area_registry/list")} == areas
        assert len(devices.commands) == 8
        saved = ha.get()["model"]
        checksum = digest(path)
        report["guest"] = check_guest(ha, base, saved, "mercadoreader")
        invalid = copy.deepcopy(saved)
        next(i for i in invalid["items"] if i["id"] == table)["position"][0] = 100
        report["invalid"] = reject(ha, invalid, path)
        outside = copy.deepcopy(saved)
        outside["placements"][0]["offset_xz"] = [0.48, 0.30]
        try:
            ha.call("quanyu_zhilian/spatial_model/set", model=outside, expected=saved)
        except ValueError as exc:
            report["ellipse"] = exc.args[0]
            assert "椭圆" in report["ellipse"]["message"]
            assert digest(path) == checksum and ha.get()["model"] == saved
        else:
            raise AssertionError("outside ellipse accepted")

        def closed(client):
            raw = client.get()
            assert raw["original_model"] == original and raw["model"] == saved
            assert saved["metadata"]["plan_geometry"] == plan
            assert digest(path) == checksum
            answer = client.query(living)
            n = answer["nodes"]
            assert n[lamp]["on_item_id"] == table and n[lamp]["placement_valid"]
            assert n[lamp]["frame"] == n[table]["frame"] == living
            assert LAMP in n[lamp]["ha"]["entity_ids"]
            assert n[table]["position"] == [-0.15, 0, -0.65]
            assert abs(n[table]["yaw"] - 0.5235987755982988) < 1e-6
            expected = [0.075884572681199, 0.42, -0.618756443470179]
            assert (
                max(abs(a - b) for a, b in zip(n[lamp]["position"], expected, strict=True)) < 1e-6
            )
            assert n[living]["temperature_entity_id"] == B
            assert (
                answer["observations"][B]["value"] == 21
                and answer["observations"][A]["value"] == 24
            )
            route_after = client.query("room:bed3", 3, kind="door")
            assert route_after["paths"] == route["paths"]
            return dict(
                living=answer,
                paths=route_after["paths"],
                store_sha256=checksum,
                original_equal=True,
            )

        with closing(HA(base, token)) as independent:
            report["closed"] = closed(independent)
    with process(cmd, port, folder) as pid, closing(HA(base, token)) as ha:
        wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
        for entity, value in ((A, 24), (B, 21), (LAMP, "off")):
            await_state(ha, entity, value)
        report["restart_pid"] = pid
        report["restart"] = closed(ha)
        wait_windows(base)
        report["reopen"] = mercado("restart")
        assert ha.get()["model"] == saved and len(devices.commands) == 8
        # Verify what Core actually served from its disposable copy.
        lab = folder / "custom_components/quanyu_zhilian"
        report["sources"] = {
            str(f.relative_to(lab)): digest(f)
            for f in sorted(lab.rglob("*"))
            if f.is_file() and f.suffix in {".py", ".js", ".css", ".json", ".glb"}
        }
        for relative, checksum in report["sources"].items():
            assert digest(COMPONENT / relative) == checksum, f"Source drift: {relative}"
        print("K-N OK", file=sys.stderr)
        if "--experience" in sys.argv:
            cursor = len(devices.commands)
            print(
                f"Temporary HA: {base}/quanyu-space-twin  user=lab  password={password}  Ctrl+C to stop",
                file=sys.stderr,
                flush=True,
            )
            try:
                while True:
                    if cursor == len(devices.commands):
                        time.sleep(0.1)
                        continue
                    value = devices.commands[cursor]["payload"]
                    cursor += 1
                    if value in ("ON", "OFF"):
                        devices.send("lab/qyzl_desk", value)
            except KeyboardInterrupt:
                pass


def verify_observations(ha, devices, browser, folder, model, path):
    rule = folder / RULE.name
    rule.write_text(RULE.read_text() + "\n" + (HERE / "humidity.yaml").read_text())
    result = REPORT["observations"] = {"rule_sha256": digest(rule)}
    for _ in range(2):
        ha.call("call_service", domain="automation", service="reload")

    def publish(key, value, availability=False):
        topic = "lab/" + key.split(".")[1]
        devices.send(topic + ("/availability" if availability else ""), str(value))

    h1, h2, c1, c2 = (
        "sensor.hum_a",
        "sensor.hum_b",
        "binary_sensor.contact_a",
        "binary_sensor.contact_b",
    )
    for entity in (h1, h2, c1, c2):
        domain, short = entity.split(".")
        contact = domain == "binary_sensor"
        config = dict(
            unique_id=short,
            default_entity_id=entity,
            name=short,
            device={"identifiers": [short], "name": short},
            state_topic="lab/" + short,
            availability_topic=f"lab/{short}/availability",
            device_class="door" if contact else "humidity",
        )
        if not contact:
            config["unit_of_measurement"] = "%"
        publish(entity, "online", True)
        publish(entity, "OFF" if contact else 45)
        devices.send(f"homeassistant/{domain}/{short}/config", json.dumps(config))
        await_state(ha, entity, "off" if contact else 45)
        entry = next(e for e in ha.call("config/entity_registry/list") if e["entity_id"] == entity)
        ha.call("config/device_registry/update", device_id=entry["device_id"], area_id="study")

    def bind(h, c):
        ha.call("config/area_registry/update", area_id="study", humidity_entity_id=h)
        model["openings"][0]["contact_entity_id"] = c
        ha.replace(model)

    def sample(h, c, percent, opened):
        data = house(ha)
        n = data["nodes"]
        assert n["room:study"]["humidity_entity_id"] == h
        assert any(h in d["humidity_entity_ids"] for d in data["devices"].values())
        for a, b in (("room:study", "room:hall"), ("room:hall", "room:study")):
            assert "door" in n[a]["members"] and n[a]["connected"] == [b]
        assert n["door"]["contact_entity_id"] == c
        obs = data["observations"]
        assert obs[h]["value"] == percent and obs[c]["value"] is opened, obs
        return {"humidity": obs[h], "door": obs[c], "node": n["door"]}

    def crossing_humidity(h, value):
        count = len(devices.commands)
        publish(h, value)
        await_state(ha, h, value)
        wait(lambda: len(devices.commands) > count)
        obs = house(ha)["observations"][h]
        record = trace(ha, obs["context_id"], "qyzl_study_humid")
        event = record["trace"]["trigger/0"][0]["changed_variables"]["trigger"]["event"]
        assert event["data"]["observation"] == obs
        assert len(devices.commands) == count + 1 and devices.commands[-1]["payload"] == "OFF"
        assert state(ha, LAMP)["state"] == "on"
        devices.send("lab/qyzl_desk", "OFF")
        return dict(observation=obs, trace=record, feedback=await_state(ha, LAMP, "off"))

    bind(h1, c1)
    result["initial"] = sample(h1, c1, 45, False)
    result["first"] = crossing_humidity(h1, 65)
    publish(h1, 42)
    await_state(ha, h1, 42)
    for key in (h1, c1):
        publish(key, "offline", True)
        await_state(ha, key, "unavailable")
    result["offline"] = sample(h1, c1, None, None)
    result["ui_offline"] = browser("unknown")
    for key, value in ((h1, 77), (c1, "ON")):
        publish(key, value)
        publish(key, "online", True)
        await_state(ha, key, 77 if key == h1 else "on")
    result["recovery"] = sample(h1, c1, 77, True)
    publish(h2, 70)
    await_state(ha, h2, 70)
    bind(h2, c2)
    result["switched"] = sample(h2, c2, 70, False)
    publish(h1, 40)
    await_state(ha, h1, 40)
    publish(h1, 85)
    await_state(ha, h1, 85)
    publish(c1, "OFF")
    await_state(ha, c1, "off")
    publish(c2, "ON")
    await_state(ha, c2, "on")
    publish(h2, 50)
    await_state(ha, h2, 50)
    result["isolated"] = sample(h2, c2, 50, True)
    assert len(devices.commands) == 5
    devices.send("lab/qyzl_desk", "ON")
    await_state(ha, LAMP, "on")
    result["second"] = crossing_humidity(h2, 68)
    result["ui_open"] = browser("opened")
    result["commands"] = devices.commands.copy()
    invalid = copy.deepcopy(model)
    invalid["openings"][0]["contact_entity_id"] = "binary_sensor.missing"
    result["invalid"] = reject(ha, invalid, path)
    assert len(devices.commands) == 6 and digest(rule) == result["rule_sha256"]

    # The original admin socket changes bindings while two HA tabs stay open.
    probe = next(d for d, v in house(ha)["devices"].items() if A in v["entity_ids"])
    ha.call("config/device_registry/update", device_id=probe, area_id="study")
    publish(A, 23)
    await_state(ha, A, 23)
    Path("dist").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir="dist") as sync, ThreadPoolExecutor(1) as pool:
        future = pool.submit(browser, "live-" + Path(sync).name)

        def signal(name):
            if future.done():
                future.result()
            return (Path(sync) / name).exists()

        wait(lambda: signal("ready"), 40)
        select(ha, A)
        wait(lambda: signal("temperature"), 15)
        publish(h1, 38)
        await_state(ha, h1, 38)
        ha.call("config/area_registry/update", area_id="study", humidity_entity_id=h1)
        wait(lambda: signal("humidity"), 15)
        model["openings"][0]["contact_entity_id"] = c1
        ha.replace(model)
        wait(lambda: signal("bound"), 15)
        for key, value in ((B, 30), (h2, 56), (c2, "OFF"), (c2, "ON")):
            publish(key, value)
            await_state(ha, key, str(value).lower())
        result["live_sample"] = sample(h1, c1, 38, False)
        assert temperature(ha, A)["value"] == 23
        (Path(sync) / "changed").touch()
        result["live_review"] = future.result()
    assert len(devices.commands) == 6


def verify_two(ha, path, devices, lamp_id, base):
    study, hall = "room:study", "room:hall"
    data = house(ha)
    ids = {k: d for d, v in data["devices"].items() for k in v["entity_ids"]}
    lamp = "ha/" + lamp_id
    ha.call("config/area_registry/create", name="Hall", floor_id=room(data)["floor_id"])

    def move(entity, area):
        ha.call("config/device_registry/update", device_id=ids[entity], area_id=area)

    move(A, "hall")
    m = json.loads((HERE / "two_rooms.json").read_text())
    m["placements"][0]["device_id"] = lamp_id
    m["placements"][1]["device_id"] = ids[B]
    jsonschema.validate(m, json.loads((COMPONENT / "data/spatial-model.schema.json").read_text()))
    ha.replace(m)
    n = house(ha)["nodes"]
    assert "ha/" + ids[A] in n[hall]["members"] and "chair" in n[hall]["members"]
    assert n["chair"]["position"] is None and n["chair"]["size"] is None
    assert n["ha/" + ids[B]]["position"] == [-2, 1, 1]
    assert n[lamp]["ha"]["device_id"] == lamp_id and n[lamp]["name"] == "New lamp"
    assert n[lamp]["position"] == [-0.5, 0.75, -0.2]
    REPORT["F"] = n

    def topology(nodes, door):
        for a, b in ((study, hall), (hall, study)):
            assert "common" in nodes[a]["members"] and ("door" in nodes[a]["members"]) == door
            assert nodes[a]["adjacent"] == [b] and nodes[a]["connected"] == ([b] if door else [])
        assert nodes["window"]["wall_id"] == "outer" and nodes["window"]["room_ids"] == [hall]
        if door:
            assert nodes["door"]["wall_id"] == "common" and nodes["door"]["room_ids"] == [
                study,
                hall,
            ]

    topology(n, True)
    query = REPORT["query"] = {}
    query["local"] = ha.query(study, kind="item")
    assert set(query["local"]["nodes"]) == {"desk"}
    query["connected"] = ha.query(study, 10)
    assert set(query["connected"]["nodes"]) == set(n)
    assert query["connected"]["paths"] == {study: [study], hall: [study, hall]}
    assert B in query["connected"]["observations"]
    assert len(ha.query(hall, 1, kind="ha_device")["nodes"]) == 3
    assert set(ha.query(study, 1, kind="door")["nodes"]) == {"door"}
    try:
        ha.query("room:absent")
    except ValueError as exc:
        assert exc.args[0]["code"] == "unknown_room"
    else:
        raise AssertionError("unknown room accepted")
    ha.replace(m | {"openings": m["openings"][1:]})
    without = house(ha)["nodes"]
    topology(without, False)
    query["removed"] = ha.query(study, 2, kind="item")
    query["adjacent"] = ha.query(study, 1, "adjacent", "item")
    assert set(query["removed"]["nodes"]) == {"desk"}
    assert set(query["adjacent"]["nodes"]) == {"desk", "chair"}
    REPORT["G"] = {"without_door": without}
    m["items"][0].update(position=[1, 0, 0.5], yaw=1.5707963267948966, name="转角桌")
    m["openings"][0].update(offset=0.6, name="书房门")
    m["placements"][1].update(position=[-1, 1, 1], yaw=0.4)
    ha.replace(m)
    updated = house(ha)["nodes"]
    topology(updated, True)
    assert updated["door"]["position"] == [0, 0, 0.6] and updated["door"]["name"] == "书房门"
    assert updated["ha/" + ids[B]]["position"] == [-1, 1, 1]
    assert all(
        abs(x - y) < 1e-8 for x, y in zip(updated[lamp]["position"], [0.8, 0.75, 0], strict=True)
    )
    REPORT["H"] = {
        "expected": [0.8, 0.75, 0],
        "actual": updated[lamp]["position"],
        "edited": updated,
    }
    bad = {}
    before = digest(path)
    for label, group, index, patch in [
        ("duplicate", "openings", 0, {"id": "desk"}),
        ("dangling", "openings", 0, {"wall_id": "absent"}),
        ("cycle", "spaces", 1, {"parent_id": hall}),
        ("outside", "items", 0, {"position": [0, 0, 1.8]}),
        ("outside_window", "openings", 1, {"width": 8}),
        ("outside_device", "placements", 1, {"position": [5, 1, 1]}),
        ("cross", "placements", 0, {"on_item_id": "chair"}),
        ("identity", "placements", 1, {"device_id": lamp_id}),
        ("wrong_edge", "walls", 0, {"side": "-x"}),
    ]:
        broken = copy.deepcopy(m)
        broken[group][index].update(patch)
        if label == "cycle":
            broken[group][2]["parent_id"] = study
        bad[label] = reject(ha, broken, path)
        assert ha.get()["model"] == m and digest(path) == before
    devices.send("lab/qyzl_b/availability", "offline")
    await_state(ha, B, "unavailable")
    offline = temperature(ha, B)
    assert not offline["available"] and offline["value"] is None
    devices.send("lab/qyzl_b/availability", "online")
    await_state(ha, B, 28)
    move(B, "hall")
    moved = room(house(ha))
    assert moved["temperature_entity_id"] is None
    devices.send("lab/qyzl_b", "21")
    await_state(ha, B, 21)
    devices.send("lab/qyzl_b", "29")
    await_state(ha, B, 29)
    devices.send("lab/qyzl_b", "21")
    await_state(ha, B, 21)
    move(B, "study")
    assert temperature(ha, B)["value"] == 21
    move(LAMP, "hall")
    assert not house(ha)["placements"][lamp_id]["valid"]
    bad["moved"] = reject(ha, m, path)
    move(LAMP, "study")
    final = house(ha)["nodes"]
    assert final == updated, {
        k: (v, updated.get(k)) for k, v in final.items() if updated.get(k) != v
    }
    assert digest(path) == before
    REPORT["I"] = dict(
        rejected=bad, offline=offline, moved=moved, before=before, after=digest(path)
    )
    return m, updated


def main():
    if "--experience" in sys.argv and "--mercado" not in sys.argv:
        raise SystemExit("--experience requires --mercado")
    if "--mercado" in sys.argv and not {"--two", "--ui", "--observe", "--attach"} <= set(sys.argv):
        raise SystemExit("--mercado requires --two --ui --observe --attach")
    if not __debug__:
        raise RuntimeError("Run without -O to enable assertions")
    with tempfile.TemporaryDirectory(prefix="quanyu-") as temp:
        folder = Path(temp)
        port = browser_port() if "--ui" in sys.argv else free_port()
        broker = free_port()
        (folder / "mosquitto.conf").write_text(
            f"listener {broker} {HOST}\nallow_anonymous true\npersistence false\n"
        )
        try:
            with process(["mosquitto", "-c", "mosquitto.conf"], broker, folder):
                with closing(Devices(broker)) as devices:
                    exercise(folder, broker, port, devices)
        except Exception:
            print((folder / "lab.log").read_text()[-6500:], file=sys.stderr)
            raise
        for line in (folder / "lab.log").read_text().splitlines():
            if " ERROR " in line or " WARNING " in line:
                print(line, file=sys.stderr)
        print(json.dumps(REPORT, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
