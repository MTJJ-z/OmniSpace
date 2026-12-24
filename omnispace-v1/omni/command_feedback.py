"""Validate simulated transport observations and independently check current state."""

from __future__ import annotations

from .bedroom import house
from .world import Sample

BASE = {"home", "kind", "source", "action_id", "node", "version", "observed_at", "assumed", "baseline"}
FIELDS = {"gateway": {"result"}, "device": {"mode", "setpoint", "registry"}}


def _bound(site, task, cmd, binding):
    plan = cmd["plan"]
    grant = site["permit"]
    return (
        cmd["transport"] == "virtual"
        and cmd["action_id"] == task["id"] + "/heat"
        and cmd["entity"] == binding.entity
        and cmd["mode"] == "heat"
        and type(cmd["setpoint"]) is int
        and cmd["setpoint"] == plan["setpoint"]
        and binding.node == plan["node"] == site["device_id"]
        and type(site["version"]) is int
        and site["version"] == plan["version"]
        and type(grant["revision"]) is int
        and grant["revision"] == plan["grant_revision"]
        and type(grant["version"]) is int
        and all(
            grant[k] == plan[k]
            for k in ("home", "room", "node", "action", "setpoint", "mode", "member", "version")
        )
        and task["id"] == plan["task_id"]
        and task["room"] == plan["room"]
        and task["member"] == plan["member"]
        and binding.registry == tuple(plan["registry"]) == tuple(grant["registry"])
        and binding.trusted
        and binding.online
        and {"mode", "setpoint"} <= set(binding.verifies)
    )


def valid(state, event):
    """A foreign, malformed or stale observation must not disturb a current one."""
    task, now, site = state["task"], state["now"], state["site"]
    if not task or task["phase"] != "tracking" or not task["command"] or not isinstance(event, dict):
        return False
    kind = event.get("kind")
    if not isinstance(kind, str) or kind not in FIELDS or set(event) - BASE - FIELDS[kind]:
        return False
    cmd = task["command"]
    at = event.get("observed_at")
    binding = house(site).lookup(site["entity"])
    if not (
        binding
        and _bound(site, task, cmd, binding)
        and not site["paused"]
        and not state["lock"]["paused"]
        and task["id"] not in state["lock"]["stopped"]
        and task["id"] in state["lock"]["sent"]
        and event.get("home") == cmd["plan"]["home"]
        and event.get("node") == binding.node
        and event.get("action_id") == cmd["action_id"]
        and type(at) is int
        and cmd["sent_at"] < at <= now <= task["deadline"]
        and now - at <= binding.ttl
        and type(event.get("version")) is int
        and event["version"] == site["version"]
        and event.get("baseline", False) is False
        and event.get("assumed", False) is False
    ):
        return False
    if kind == "gateway":
        return event.get("source") == "virtual_gateway" and event.get("result") in (
            "output_level_only",
            "transmitted_only",
        )
    return (
        event.get("source") == "climate_report"
        and isinstance(event.get("registry"), (list, tuple))
        and tuple(event["registry"]) == binding.registry
        and event.get("mode") in ("heat", "cool", "off")
        and type(event.get("setpoint")) in (int, float)
        and 5 <= event["setpoint"] <= 40
    )


def order(task, event):
    """Only a strictly newer sample can clear a contested observation."""
    channel, at = event["kind"], event["observed_at"]
    cursors = task.setdefault("response_order", {})
    cursor = cursors.get(channel)
    fields = {"gateway": ("result",), "meter": ("value",), "device": ("mode", "setpoint")}[channel]
    claim = [event[key] for key in fields]
    if channel == "gateway":
        # A new read of the same physical emission can be weaker than an
        # earlier one. Keep its time for collision detection but count only
        # the strongest evidence of this single command. JSON keys are text.
        seen = task.setdefault("gateway_reads", {})
        if seen.get(str(at)) == claim:
            return "duplicate"
        if cursor is None or at > cursor["latest"]:
            seen[str(at)] = claim
    if cursor is None or at > cursor["latest"]:
        cursors[channel] = {"status": "current", "latest": at, "claim": claim}
        if (
            channel == "gateway"
            and task["gateway"]
            and (
                task["gateway"]["result"] == "transmitted_only"
                or task["gateway"]["result"] == event["result"]
            )
        ):
            return "duplicate"
        return "current"
    # A second copy of a sample we already accepted is a replay, even
    # after a newer observation. It carries no new evidence in either direction.
    if at == cursor["latest"] and claim == cursor["claim"]:
        return "duplicate"
    if at < cursor["latest"]:
        for logged in reversed(task["events"]):
            prior = logged.get("receipt")
            if (
                prior
                and prior["kind"] == channel
                and prior["observed_at"] == at
                and all(prior.get(k) == event.get(k) for k in fields)
            ):
                return "duplicate"
    reason = "conflict" if at == cursor["latest"] else "late"
    if cursor["status"] == "conflict" or cursor["status"] == reason:
        return "duplicate"
    cursor["status"] = reason
    return reason


def current(task, site, scene):
    """A matched historical reply cannot prove that both live facts still hold."""
    if not task or not task["command"]:
        return {"status": "not_requested"}
    previous = task.get("response_order", {}).get("device", {})
    device = task["device"]
    if not device:
        return {"status": "unknown", "reason": previous.get("status", "missing")}
    graph = scene.graph
    cmd = task["command"]
    if (
        previous.get("status") != "current"
        or previous.get("latest") != device["observed_at"]
        or device["action_id"] != cmd["action_id"]
        or previous.get("claim") != [device["mode"], device["setpoint"]]
    ):
        return {"status": "unknown", "reason": "unverified"}
    binding = graph.lookup(site["entity"])
    if not binding or not _bound(site, task, cmd, binding):
        return {"status": "unknown", "reason": "binding_changed"}
    mode = scene.ac_mode
    target = graph.fact([Sample(**r) for r in site["samples"]], binding.node, "setpoint", scene.now)
    facts = (mode, target)
    evidence = {k: f.evidence for k, f in zip(("mode", "setpoint"), facts, strict=True)}
    for f in facts:
        if not f.valid:
            return {"status": "unknown", "reason": f.validity, "evidence": evidence}
    timestamps = set()
    for item in (*mode.evidence, *target.evidence):
        if (
            item["baseline"]
            or item["observed_at"] < device["observed_at"]
            or item["source_ref"] != binding.node
            or tuple(item["registry"]) != binding.registry
            or item["lineage"] != binding.lineage
        ):
            return {"status": "unknown", "reason": "unverified", "evidence": evidence}
        timestamps.add(item["observed_at"])
    if len(timestamps) != 1:
        return {"status": "unknown", "reason": "partial", "evidence": evidence}
    ok = device["matched"] and mode.value == cmd["mode"] and target.value == cmd["setpoint"]
    return {
        "status": "matched" if ok else "mismatch",
        "mode": mode.value,
        "setpoint": target.value,
        "at": timestamps.pop(),
        "evidence": evidence,
    }
