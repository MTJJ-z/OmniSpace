"""Headless relation exercise in the temporary Core and MQTT lab."""

import copy
import json
import sys
import time
from contextlib import closing

ROOM = "room:living"
TABLE = "furniture:living-table"
SECOND = "light.second"


def verify_relation(folder, base, token, devices, cmd, port, lamp_id, lab):
    rule = folder / "automations.yaml"
    rule.write_bytes((lab.HERE / "relation.yaml").read_bytes())
    report = lab.REPORT["relation"] = {"sha256": lab.digest(rule), "runs": []}
    send = devices.send
    send("lab/second", "OFF")
    send("lab/second/availability", "online")
    send(
        "homeassistant/light/second/config",
        json.dumps(
            dict(
                unique_id="second",
                default_entity_id=SECOND,
                name="second",
                device={"identifiers": ["second"], "name": "second"},
                state_topic="lab/second",
                command_topic="lab/second/set",
                availability_topic="lab/second/availability",
            )
        ),
    )
    for probe in ("qyzl_a", "qyzl_b"):
        send("lab/" + probe, "23")
        send("lab/" + probe + "/availability", "online")

    def set_temp(source, value):
        send("lab/" + source.split(".")[1], str(value))
        lab.await_state(ha, source, value)

    def save(*ids, bound=True, move=False):
        expected = ha.get()["model"]
        m = copy.deepcopy(expected)
        room = next(r for r in m["spaces"] if r["id"] == ROOM)
        if bound:
            room["ha"]["area_id"] = "study"
        else:
            room["ha"].pop("area_id", None)
        if move:
            table = next(i for i in m["items"] if i["id"] == TABLE)
            table["position"][0] += 0.05
            table.update(yaw=0.52, name="新茶几")
        m["placements"] = [
            dict(device_id=d, on_item_id=TABLE, offset_xz=[0.18 if i == 0 else -0.18, 0.14])
            for i, d in enumerate(ids)
        ]
        ha.call("quanyu_zhilian/spatial_model/set", model=m, expected=expected)
        assert ha.get()["model"] == m

    def reject(key, reason, context="absent", area="study"):
        result = ha.call(
            "call_service",
            domain="quanyu_zhilian",
            service="resolve_support_light",
            service_data=dict(
                room_id=ROOM, item_id=TABLE, area_id=area, source=lab.B, observation_context=context
            ),
            return_response=True,
        )["response"]
        assert result["reason"] == reason, result
        report[key] = dict(
            result=result, room=lab.house(ha)["rooms"][ROOM], commands=len(devices.commands)
        )

    def cross(source, reason, target=None):
        start = len(devices.commands)
        set_temp(source, 23)
        set_temp(source, 29)
        query = ha.query(ROOM)
        if reason == "unbound_room":
            assert source not in query["observations"]
            context = lab.state(ha, source)["context"]["id"]
        else:
            obs = query["observations"][source]
            assert obs["value"] == 29
            context = obs["context_id"]

        def complete():
            try:
                record = lab.trace(ha, context, "qyzl_table_warm")
            except AssertionError:
                return None
            return record if record["timestamp"].get("finish") else None

        trace = lab.wait(complete)
        time.sleep(0.3)
        steps = trace["trace"]
        match = steps["action/0"][0]["changed_variables"]["match"]
        assert match["reason"] == reason, match
        assert trace["last_step"] == ("action/2" if target else "action/1")
        run = dict(
            query=query, trace=trace, commands=devices.commands[start:], match=match, pid=pid
        )
        report["runs"].append(run)
        if target:
            assert match["entity_id"] == target
            params = steps["action/2"][0]["result"]["params"]
            assert params["domain"] == "light" and params["service"] == "turn_on"
            assert params["target"]["entity_id"] == [target]
            topic = "lab/second/set" if target == SECOND else "lab/lamp/set"
            assert [(c["topic"], c["payload"]) for c in run["commands"]] == [(topic, "ON")]
            assert any(
                n.get("on_item_id") == TABLE and target in n["ha"]["entity_ids"]
                for n in query["nodes"].values()
            )
            run["before_feedback"] = lab.await_state(ha, target, "off")
            state_topic = "lab/" + target.split(".")[1]
            send(state_topic, "ON")
            run["feedback"] = lab.await_state(ha, target, "on")
            lab.await_state(ha, lab.LAMP if target == SECOND else SECOND, "off")
            send(state_topic, "OFF")
            lab.await_state(ha, target, "off")
        else:
            assert not run["commands"]
        print(reason, target, file=sys.stderr)

    saved = None
    for boot in range(2):
        with lab.process(cmd, port, folder) as pid, closing(lab.HA(base, token)) as ha:
            lab.wait(lambda: ha.call("get_config")["state"] == "RUNNING", 45)
            for entity in (lab.LAMP, SECOND):
                lab.await_state(ha, entity, "off")
            assert lab.digest(rule) == report["sha256"]
            if boot:
                assert ha.get()["model"] == saved
                lab.await_state(ha, lab.B, 29)
                assert len(devices.commands) == 3
                cross(lab.B, "unique", SECOND)
                assert len(devices.commands) == 4
                break
            for source in (lab.A, lab.B):
                lab.await_state(ha, source, 23)
            second = next(
                e["device_id"]
                for e in ha.call("config/entity_registry/list")
                if e["entity_id"] == SECOND
            )
            ha.call("config/device_registry/update", device_id=second, area_id="study")
            original = json.loads(
                (lab.COMPONENT / "data/residential-approval.fixture.json").read_bytes()
            )
            ha.replace(original)
            ha.call(
                "quanyu_zhilian/spatial_model/set",
                model=ha.get()["editable_seed"],
                expected=original,
            )
            save(lamp_id)
            cross(lab.A, "unique", lab.LAMP)
            set_temp(lab.A, 23)
            save(second, move=True)
            set_temp(lab.B, 29)
            lab.select(ha, lab.B)
            set_temp(lab.A, 31)
            time.sleep(0.5)
            assert len(devices.commands) == 1
            reject(
                "switch",
                "stale_observation",
                report["runs"][0]["query"]["observations"][lab.A]["context_id"],
            )
            reject("foreign", "wrong_area", area="other")
            cross(lab.B, "unique", SECOND)
            save()
            cross(lab.B, "no_light")
            save(lamp_id, second)
            cross(lab.B, "ambiguous")
            save(second)
            send("lab/second/availability", "offline")
            lab.await_state(ha, SECOND, "unavailable")
            cross(lab.B, "unavailable")
            send("lab/second/availability", "online")
            lab.await_state(ha, SECOND, "off")
            save(bound=False)
            cross(lab.B, "unbound_room")
            save(second)
            set_temp(lab.B, 23)
            send("lab/qyzl_b/availability", "offline")
            lab.await_state(ha, lab.B, "unavailable")
            reject("missing", "missing_temperature")
            send("lab/qyzl_b", "29")
            send("lab/qyzl_b/availability", "online")
            lab.await_state(ha, lab.B, 29)
            time.sleep(0.5)
            assert len(devices.commands) == 2
            cross(lab.B, "unique", SECOND)
            saved = ha.get()["model"]
    report["commands"] = devices.commands
    report["final_sha256"] = lab.digest(rule)
