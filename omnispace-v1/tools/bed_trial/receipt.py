"""One local snapshot of the result channels and their binding and order fences.

Imported by both the disposable component and the offline verifier. No HA
dependencies, service access or command transport.
"""

from __future__ import annotations

from . import gate as g

FIELDS = (
    "mode",
    "setpoint",
    "temperature",
    "temperature_unit",
    "cause",
    "serial",
    "sampled",
    "assumed_state",
    "restored",
    "unit_of_measurement",
    "device_class",
    "state_class",
    "reported",
    "value",
)
OUTPUTS = ("idle", "output_level_only", "transmitted_only")


class ReceiptOrder(g.SampleOrder):
    keys = (g.AC, g.TEMP, g.IR)

    @staticmethod
    def claim(key, attrs):
        # One HA state change can update only the display or only the MQTT
        # attributes. The display and the actual payload must agree.
        cause, serial = attrs.get("cause"), attrs.get("serial")
        if type(cause) is not str or type(serial) is not int or serial < 1:
            return None
        if key == g.IR:
            value = attrs.get("value")
            return (value, cause) if value in OUTPUTS else None
        value = g.SampleOrder.claim(key, attrs)
        return (value, cause) if value is not None else None

    @staticmethod
    def agrees(key, row, claim):
        if claim is None:
            return False
        if key == g.IR:
            return row.get("state") == claim[0]
        return g.SampleOrder.agrees(key, row, claim[0])


def stopped(grant, paused):
    if grant["stopped"]:
        return grant["stopped"]
    return "pause" if paused else None


def snapshot(grant, paused, scene, order, nonce, when):
    """Keep only in-scope channels. A stop can be reported without reading HA."""
    reason = stopped(grant, paused)
    proof = dict(
        task=grant["task"],
        revision=grant["revision"],
        version=grant["version"],
        at=when,
        stopped=reason,
        consumed=grant["consumed"],
        live_binding=None,
        identity_changed=None,
        binding_since=None,
        order={},
    )
    states = {}
    if scene is not None and reason in (None, "takeover"):
        proof.update(
            live_binding=scene["epoch"],
            identity_changed=scene["model_changed"]
            or scene["ids"] != grant["ids"]
            or scene["targets"] != [g.AC],
            binding_since=order.since,
        )
        # Outside the authorised room or after a binding change the old task
        # has no claim to the new room's readings.
        if not proof["identity_changed"] and proof["live_binding"] == proof["version"]:
            for key in ReceiptOrder.keys:
                row = scene["values"].get(key)
                if row is None:
                    continue
                if reason == "takeover":
                    attrs = row["attributes"]
                    if (
                        key != g.AC
                        or attrs.get("cause") != "manual"
                        or grant.get("manual") != (attrs.get("sampled"), attrs.get("serial"))
                    ):
                        continue
                states[key] = dict(
                    state=row["state"],
                    device=scene["ids"][key],
                    verified=True,
                    registry=[key.split(".")[0], "mqtt", g.scoped(nonce, key)],
                    native_class=row["native_class"],
                    class_override=row["class_override"],
                    attributes={k: v for k, v in row["attributes"].items() if k in FIELDS},
                )
            proof["order"] = {k: order.inspect(k, row) for k, row in states.items()}
    if reason and not states:
        proof.update(live_binding=None, identity_changed=None, binding_since=None)
    return dict(result="observed", states=states, proof=proof)


def boundary(proof, grant, task, sent, now):
    """Only a receipt for the original consumed task can contribute evidence."""
    if (
        not proof
        or not grant
        or proof.get("task") != task
        or grant.get("task") != task
        or set(grant.get("ids", {})) != set(g.REQUIRED)
        or type(grant.get("version")) is not int
        or type(grant.get("revision")) is not int
        or not g._number(grant.get("at"))
        or proof.get("consumed") is not True
        or not g._number(proof.get("at"))
        or not sent["received"] <= proof["at"] <= now
    ):
        return "unverified"
    reason = proof.get("stopped")
    if reason is not None:
        return (
            reason
            if reason in ("takeover", "cancel", "pause", "revise", "revoke", "rebind")
            else "unverified"
        )
    for key in ("revision", "version"):
        if type(proof.get(key)) is not int or proof[key] != grant.get(key):
            return "binding_changed" if key == "version" else "revise"
    if (
        proof.get("identity_changed") is not False
        or type(proof.get("live_binding")) is not int
        or proof["live_binding"] != grant["version"]
        or not g._number(proof.get("binding_since"))
        or not 0 <= proof["binding_since"] <= grant["at"] <= sent["received"]
    ):
        return "binding_changed"
    return None


def eligible(key, row, proof, grant):
    registry = (grant.get("registry") or {}).get(key)
    if not registry or not row or row.get("registry") != registry:
        return False
    cursor = (proof.get("order") or {}).get(key)
    attrs = (row or {}).get("attributes", {})
    if not cursor or cursor.get("status") != "current" or not g._number(cursor.get("latest")):
        return False
    return bool(
        proof.get("identity_changed") is False
        and proof.get("live_binding") == grant.get("version")
        and g._number(proof.get("binding_since"))
        and g.trusted_state(row, proof["at"])
        and cursor["latest"] == attrs["sampled"]
        and attrs["sampled"] >= proof["binding_since"]
        and ReceiptOrder.agrees(key, row, ReceiptOrder.claim(key, attrs))
        and (key != g.TEMP or attrs.get("cause") == "independent")
    )
