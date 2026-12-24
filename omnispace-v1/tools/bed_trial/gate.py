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


# Only these three instruments can establish the conditions for heating.
ORDERED = (TEMP, PIR, AC)
SENSOR_TYPES = {TEMP: "temperature", PIR: "occupancy"}


def matches_sensor(key, row):
    """A door, a motion detector and an occupancy sensor can all report off."""
    attrs = row.get("attributes") or {}
    expected = SENSOR_TYPES[key]
    return (
        row.get("native_class") == expected
        and row.get("class_override") in (None, expected)
        and attrs.get("device_class") == expected
        and attrs.get("state_class") in ((None, "measurement") if key == TEMP else (None,))
        and (key != PIR or attrs.get("unit_of_measurement") is None)
    )


def _number(v):
    return (type(v) is float and math.isfinite(v)) or (type(v) is int and abs(v) < 2**53)


def _channel(key, attrs):
    # The disposable MQTT fixture publishes a single scalar/tuple, serial and
    # sample clock together. HA may update the displayed state separately.
    serial = attrs.get("serial")
    if type(serial) is not int or serial < 1:
        return None
    value = attrs.get("value")
    if key == TEMP and _number(value):
        return value
    if key == PIR and value in ("ON", "OFF"):
        return value.lower()
    if key == AC and attrs.get("mode") in ("off", "heat", "cool") and _number(attrs.get("setpoint")):
        return attrs["mode"], attrs["setpoint"]
    return None


def _matches(key, row, claim):
    if claim is None:
        return False
    state = row.get("state")
    if key == TEMP:
        try:
            return type(state) is str and float(state) == claim
        except (TypeError, ValueError, OverflowError):
            return False
    if key == AC:
        target = row["attributes"].get("temperature")
        return _number(target) and (state, target) == claim
    return state == claim


class SampleOrder:
    """Cache only the most recent measurement per fixture, never command intent."""

    keys = ORDERED
    claim = staticmethod(_channel)
    agrees = staticmethod(_matches)

    def __init__(self, since=0):
        self.latest = {}
        self.since = since

    def rebind(self, since):
        self.since = max(since, self.since)
        self.latest.clear()

    def observe(self, key, attrs, reported):
        if key not in self.keys:
            return
        instant = attrs.get("sampled")
        if not (_number(instant) and _number(reported) and self.since <= instant <= reported):
            return
        if attrs.get("assumed_state") or attrs.get("restored"):
            return
        claim = self.claim(key, attrs)
        previous = self.latest.get(key)
        if previous is None or instant > previous[0]:
            self.latest[key] = (instant, claim, False)
        elif instant == previous[0] and claim != previous[1]:
            self.latest[key] = (instant, previous[1], True)

    def inspect(self, key, row):
        instant, claim, conflict = self.latest.get(key, (None, None, False))
        attrs = (row or {}).get("attributes", {})
        t = attrs.get("sampled")
        if _number(t) and t < self.since:
            status = "previous_binding"
        elif instant is None or not _number(t) or t > instant:
            status = "unseen"
        elif t < instant:
            status = "late"
        elif conflict:
            status = "conflict"
        elif claim != self.claim(key, attrs) or not self.agrees(key, row, claim):
            status = "inconsistent"
        else:
            status = "current"
        return dict(status=status, latest=instant)

    def check(self, values):
        return {k: self.inspect(k, values.get(k)) for k in self.keys}


def scoped(nonce, key):
    return "trial_" + nonce + "_" + TAGS[key]


def trusted_state(state, now):
    if not state or state["state"] in ("unavailable", "unknown"):
        return False
    attrs = state["attributes"]
    for key in ("reported", "sampled"):
        stamp = attrs.get(key)
        if not _number(stamp) or stamp < 0 or not 0 <= now - stamp <= TTL:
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


def decline_without_reading(grant, plan, nonce, now):
    """A revoked, stale or unrelated request gets no current household data."""
    if not grant:
        return "not_armed"
    if grant["stopped"] in ("cancel", "revoke", "pause", "takeover", "revise", "rebind"):
        return grant["stopped"]
    if not grant["at"] <= now < grant["expires"]:
        return grant["stopped"] or ("duplicate" if grant["consumed"] else "expired")
    if grant["mode"] in ("observe", "ir"):
        return "observe" if grant["mode"] == "observe" else "cannot_verify"
    if not same_scope(plan, expected(grant, nonce)):
        return "out_of_scope"
    return None


def same_scope(plan, required):
    return plan == required and all(type(plan[k]) is type(v) for k, v in required.items())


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
    if not same_scope(plan, required):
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
    if not matches_sensor(TEMP, values[TEMP]):
        return "signal_type_changed"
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
    if not matches_sensor(PIR, values[PIR]):
        return "signal_type_changed"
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
    for key in ORDERED:
        evidence = scene.get("order", {}).get(key) or {}
        if evidence.get("status") == "late":
            return "late_sample"
        if evidence.get("status") == "conflict":
            return "sample_conflict"
        latest = evidence.get("latest")
        if (
            evidence.get("status") != "current"
            or not _number(latest)
            or latest != values[key]["attributes"]["sampled"]
        ):
            return "unconfirmed_sample"
    return "accepted"
