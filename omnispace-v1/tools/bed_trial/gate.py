"""Independent checks for the one command in the disposable bedroom experiment.

No plan supplies an entity address, a broker, a grant or its own confirmation.
"""

from __future__ import annotations

import math

FIXTURE = "Core-bedroom"
ROOM = "room:master"
TEMP = "sensor.omni_bed_meter"
PIR = "binary_sensor.omni_bed_motion"
AC = "climate.omni_bed_unit"
IR = "sensor.omni_bed_ir"
SPARE = "climate.omni_bed_spare"
TAGS = {TEMP: "meter", PIR: "motion", AC: "unit", IR: "ir", SPARE: "spare"}
REQUIRED = (AC, TEMP, PIR, IR)
WINDOW = 60
TTL = 120
MODES = ("auto", "confirm", "observe", "ir")


def scoped(nonce, key):
    return "trial_" + nonce + "_" + TAGS[key]


def trusted_state(state, now):
    if not state or state["state"] in ("unavailable", "unknown"):
        return False
    attrs = state["attributes"]
    for key in ("reported", "sampled"):
        stamp = attrs.get(key)
        if type(stamp) not in (int, float) or not math.isfinite(stamp) or not 0 <= now - stamp <= TTL:
            return False
    return (
        not attrs.get("restored")
        and not attrs.get("assumed_state")
        and attrs.get("sampled") <= attrs.get("reported")
    )


def expected(grant, nonce):
    return dict(
        task_id=grant["task"],
        home=FIXTURE,
        member="U",
        room=ROOM,
        node="ha/" + grant["ids"][AC],
        registry=["climate", "mqtt", scoped(nonce, AC)],
        action="set_heat",
        setpoint=26,
        mode=grant["mode"],
        grant_revision=grant["revision"],
        version=grant["version"],
        expires=grant["expires"],
    )


def decide(grant, plan, nonce, scene, now):
    if grant is None:
        return "not_armed"
    if grant["stopped"]:
        return grant["stopped"]
    if grant["consumed"]:
        return "duplicate"
    if grant["mode"] == "observe":
        return "observe"
    if grant["mode"] == "ir":
        return "cannot_verify"
    if grant["mode"] not in ("auto", "confirm"):
        return "out_of_scope"
    if not grant["at"] <= now < grant["expires"]:
        return "expired"
    if grant["mode"] == "confirm":
        ack = grant.get("ack")
        if (
            not ack
            or not grant["at"] <= ack["at"] <= now
            or ack["by"] != "U"
            or any(ack[k] != grant[k] for k in ("task", "revision", "version"))
        ):
            return "no_confirmation"
    required = expected(grant, nonce)
    if plan != required or any(type(plan[k]) is not type(v) for k, v in required.items()):
        return "out_of_scope"
    if scene["model_changed"] or scene["ids"] != grant["ids"]:
        return "binding_changed"
    if scene["targets"] != [AC]:
        return "ambiguous_target"
    if scene["epoch"] != grant["version"]:
        return "binding_changed"
    values = scene["values"]
    if not trusted_state(values.get(TEMP), now):
        return "temperature_unknown"
    if values[TEMP]["attributes"].get("unit_of_measurement") != "°C":
        return "temperature_unknown"
    try:
        temp = float(values[TEMP]["state"])
    except (TypeError, ValueError, OverflowError):
        return "temperature_unknown"
    if not math.isfinite(temp) or not 5 <= temp < 25:
        return "not_cold"
    if not trusted_state(values.get(PIR), now) or values[PIR]["state"] != "off":
        return "not_empty"
    if not trusted_state(values.get(AC), now) or values[AC]["state"] != "off":
        return "unit_not_off"
    attr = values[AC]["attributes"]
    if (
        "heat" not in (attr.get("hvac_modes") or ())
        or attr.get("mode") != "off"
        or attr.get("temperature_unit") != "°C"
        or type(attr.get("setpoint")) not in (int, float)
        or not 16 <= attr["setpoint"] <= 32
        or attr.get("temperature") != attr["setpoint"]
    ):
        return "cannot_verify"
    return "accepted"
