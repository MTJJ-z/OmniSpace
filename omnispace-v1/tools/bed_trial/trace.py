"""Evidence checks for reported climate mode, gateway and independent temperature."""

from __future__ import annotations

from . import gate as g
from . import receipt


def status_at(events, grant, task, sent, deadline):
    """Only observations seen by the cutoff are eligible, even if backdated.

    Keep raw late receipts for inspection. Age the last visible values up
    to the cutoff so an expired temperature cannot establish success.
    """
    cutoff = min(events[-1]["at"], deadline)
    source = next((e for e in reversed(events) if e["at"] <= cutoff), None)
    states, reason = {}, None
    if source:
        proof = source.get("proof")
        reason = receipt.boundary(proof, grant, task, sent, source["at"])
        # A manual stop remains final if a later frame displays heat again.
        # It can carry a manual report, never a new positive result.
        if reason in (None, "takeover"):
            for key in receipt.ReceiptOrder.keys:
                row = source["states"].get(key)
                if reason and (
                    key != g.AC or (row or {}).get("attributes", {}).get("cause") != "manual"
                ):
                    continue
                if row and receipt.eligible(key, row, proof, grant):
                    states[key] = row
    status = classify(states, grant["ids"], task, sent, cutoff)
    if reason is not None:
        status["stopped"] = reason
    return status, source["at"] if source else None


def classify(states, ids, task, sent, now):
    if len(set(ids.values())) != len(g.REQUIRED):
        raise ValueError("证据来源不独立")
    after = None if sent is None else sent["received"]
    status = {
        "command": after is not None,
        "ir": None,
        "device": None,
        "temperature": None,
        "reached": None,
        "matched": None,
    }
    if after is None or after > now:
        return status
    if sent["command"] != {"task": task, "mode": "heat", "setpoint": 26} or sent["retained"]:
        raise ValueError("命令与任务不符或被保留")

    def observed(key):
        row = states.get(key)
        return bool(
            row
            and row.get("device") == ids[key]
            and row.get("verified") is True
            and g.trusted_state(row, now)
            and after < row["attributes"]["sampled"]
        )

    if observed(g.IR):
        ir = states[g.IR]
        if ir["attributes"].get("cause") == task and ir["state"] in (
            "output_level_only",
            "transmitted_only",
        ):
            status["ir"] = ir["state"]
    if observed(g.AC):
        ac = states[g.AC]
        a = ac["attributes"]
        target = a.get("temperature")
        if (
            a.get("cause") in (task, "manual")
            and ac["state"] == a.get("mode")
            and a["mode"] in ("heat", "off", "cool")
            and a.get("temperature_unit") == "°C"
            and type(target) in (int, float)
            and 16 <= target <= 32
            and a.get("setpoint") == target
        ):
            status["device"] = {
                "mode": ac["state"],
                "setpoint": target,
                "manual": a["cause"] == "manual",
            }
            status["matched"] = ac["state"] == "heat" and target == 26 and a["cause"] == task
    if (
        observed(g.TEMP)
        and g.matches_sensor(g.TEMP, states[g.TEMP])
        and states[g.TEMP]["attributes"].get("unit_of_measurement") == "°C"
    ):
        try:
            t = float(states[g.TEMP]["state"])
        except (TypeError, ValueError, OverflowError):
            return status
        if 5 <= t <= 40:
            status["temperature"] = t
            status["reached"] = 25 <= t <= 27
    return status


def finish(status, at, deadline, previous=None):
    """An overdue message is only an entry in the test report."""
    if previous is not None:
        return previous
    unit = status["device"]
    note = None
    if status.get("stopped") is not None:
        result = status["stopped"]
    elif unit and unit["manual"]:
        result = "takeover"
    elif status["matched"] is False:
        result = "mismatch"
    elif status["matched"] and status["reached"]:
        result = "done"
    elif at < deadline:
        return None
    elif status["matched"] and status["reached"] is False:
        result = "not_reached"
        note = "设备已响应，独立温度计尚未进入舒适范围"
    elif status["matched"]:
        result = "room_unknown"
        note = "设备已响应，缺少到期时的独立温度证据"
    else:
        result = "response_unknown"
        note = "空调是否执行未知，不重试"
    return dict(
        result=result, at=at, notices=[] if note is None else [dict(local_only=True, text=note, at=at)]
    )
