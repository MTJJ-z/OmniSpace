"""Copied only into a fresh loopback HA profile by tools.isolated.disposable("bed").

This module is a test fixture. It refuses to load outside its one-shot test harness.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

from . import gate as g
from . import receipt

DOMAIN = "omni_trial"


def _runtime(folder):
    guard = sys.modules.get("sitecustomize")
    name = os.environ.get("OMNI_TRIAL_ID", "")
    port = os.environ.get("OMNI_TRIAL_BROKER", "")
    if not (
        getattr(guard, "OMNI_LOOPBACK", False)
        and folder.name.startswith("omnispace-lab-")
        and os.environ.get("OMNI_TRIAL_ROOT") == str(folder)
        and re.fullmatch("[a-f0-9]{24}", name)
        and port.isdecimal()
        and 1024 < int(port) < 65536
    ):
        return None
    return name, int(port)


async def async_setup(hass, config):
    env = _runtime(Path(hass.config.config_dir))
    if not env:
        return False
    nonce, broker = env

    import voluptuous as vol
    from custom_components.quanyu_zhilian.house import belongs, project_house
    from custom_components.quanyu_zhilian.spatial_model import SPATIAL_STORE_KEY
    from homeassistant.components import mqtt
    from homeassistant.core import SupportsResponse, callback
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.service import async_register_admin_service
    from homeassistant.helpers.storage import Store

    log = Store(hass, 1, "omni_trial.started", private=True, atomic_writes=True)
    started = await log.async_load() or []
    grant = None
    lock = asyncio.Lock()
    paused = False

    epoch = 1
    order = g.SampleOrder(time.time())
    feedback = receipt.ReceiptOrder(order.since)

    @callback
    def changed_binding(event):
        nonlocal epoch
        # This disposable home contains only trial devices. Treat every
        # registry edit as a new binding, even if an old value is restored.
        epoch += 1
        order.rebind(time.time())
        feedback.rebind(order.since)

    for event in (
        "entity_registry_updated",
        "device_registry_updated",
        "area_registry_updated",
        "quanyu_zhilian_spatial_model_updated",
    ):
        hass.bus.async_listen(event, changed_binding)

    @callback
    def observed(event):
        key = event.data.get("entity_id")
        if key not in g.ORDERED and key not in feedback.keys:
            return
        state = event.data.get("new_state")
        if not state:
            return
        reported = state.last_updated.timestamp()
        order.observe(key, state.attributes, reported)
        feedback.observe(key, state.attributes, reported)
        if (
            key != g.AC
            or grant is None
            or grant["stopped"]
            or state.attributes.get("cause") != "manual"
        ):
            return
        sampled = state.attributes.get("sampled")
        if type(sampled) in (int, float) and grant["at"] <= sampled <= time.time():
            grant["stopped"] = "takeover"
            grant["manual"] = (sampled, state.attributes.get("serial"))

    hass.bus.async_listen("state_changed", observed)

    def is_lab():
        entries = hass.config_entries.async_entries("mqtt")
        if len(entries) != 1 or entries[0].disabled_by:
            return False
        settings = entries[0].data
        return settings.get("broker") == "127.0.0.1" and settings.get("port") == broker

    async def owner(call):
        identifier = call.context.user_id
        actor = await hass.auth.async_get_user(identifier) if identifier else None
        return bool(actor and actor.is_active and actor.is_owner)

    async def snapshot(*, for_result=False):
        model = await hass.data[SPATIAL_STORE_KEY].async_get()
        house = project_house(hass, model)
        room = house["rooms"].get(g.ROOM) or {}
        registry = er.async_get(hass)
        ids = {}
        values = {}
        targets = []
        changed = grant is not None and grant["model"] != model
        changed = (
            changed or room.get("area_id") != "master" or room.get("temperature_entity_id") != g.TEMP
        )
        for key in g.REQUIRED:
            entry = registry.async_get(key)
            if (
                entry is None
                or entry.platform != "mqtt"
                or entry.unique_id != g.scoped(nonce, key)
                or not entry.device_id
                or not belongs(hass, key, "master")
            ):
                changed = True
                continue
            ids[key] = entry.device_id
            if for_result and epoch != grant["version"]:
                continue
            state = hass.states.get(key)
            if state:
                values[key] = dict(
                    state=state.state,
                    native_class=entry.original_device_class,
                    class_override=entry.device_class,
                    attributes=dict(state.attributes) | {"reported": state.last_updated.timestamp()},
                )
        if len(set(ids.values())) != len(g.REQUIRED):
            changed = True
        for source in hass.states.async_entity_ids("climate"):
            if belongs(hass, source, "master"):
                targets.append(source)
        return model, dict(
            ids=ids,
            values=values,
            model_changed=changed,
            targets=targets,
            epoch=epoch,
            order=order.check(values),
        )

    async def control(call):
        nonlocal grant, paused
        if not await owner(call):
            return {"result": "not_owner"}
        case = call.data["task"]
        op = call.data["op"]
        async with lock:
            if not is_lab():
                return {"result": "broker_mismatch"}
            if op == "resume":
                paused = False
                return {"result": "resumed"}
            if op == "begin":
                if case in started:
                    return {"result": "already_started"}
                if paused:
                    return {"result": "paused"}
                # The recorded arm is a tombstone, never a queue. Nothing grants
                # command authority after the owning HA process goes away.
                grant = None
                model, scene = await snapshot()
                if scene["model_changed"]:
                    return {"result": "binding_changed"}
                started.append(case)
                await log.async_save(list(started))
                at = time.time()
                grant = dict(
                    task=case,
                    at=at,
                    expires=at + g.WINDOW,
                    mode=call.data["mode"],
                    ids=scene["ids"],
                    model=model,
                    revision=len(started),
                    version=scene["epoch"],
                    stopped=None,
                    consumed=False,
                    ack=None,
                )
                return {
                    "result": "armed",
                    **{
                        k: grant[k]
                        for k in ("task", "at", "expires", "mode", "revision", "version", "ids")
                    },
                }
            if grant is None or case != grant["task"]:
                return {"result": "not_armed"}
            if op == "seal":
                if not grant["consumed"] or grant.get("sealed"):
                    return {"result": "not_current"}
                grant["sealed"] = True
                return {"result": "sealed", "at": time.time()}
            if op == "confirm":
                if (
                    grant["mode"] != "confirm"
                    or grant["ack"]
                    or grant["consumed"]
                    or grant["stopped"]
                    or time.time() >= grant["expires"]
                ):
                    return {"result": "unavailable"}
                grant["ack"] = {k: grant[k] for k in ("task", "revision", "version")} | {
                    "at": time.time(),
                    "by": "U",
                }
                return {"result": "confirmed"}
            if op == "pause":
                paused = True
            if grant["stopped"] and op != "revoke":
                return {"result": grant["stopped"]}
            if op == "revise":
                grant["revision"] += 1
            if op == "rebind":
                grant["version"] += 1
            grant["stopped"] = op
            return {"result": op}

    async def evidence(call):
        if not await owner(call):
            return {"result": "not_owner"}
        async with lock:
            if (
                not is_lab()
                or not grant
                or call.data["task"] != grant["task"]
                or not grant["consumed"]
                or grant.get("sealed")
            ):
                return {"result": "not_current"}

            # Open for at most one window from reservation, even when the
            # observing process disconnects without explicitly sealing it.
            def closed(at):
                if (
                    at >= grant["feedback_until"]
                    or time.monotonic() >= grant["stop_clock"]
                    or at < grant["reserved"]
                ):
                    grant["sealed"] = True
                    return {"result": "closed", "at": at, "due": grant["feedback_until"]}
                return None

            if expired := closed(time.time()):
                return expired
            scene = None
            reason = receipt.stopped(grant, paused)
            if reason is None or (reason == "takeover" and grant.get("manual")):
                _, scene = await snapshot(for_result=True)
            # No await between this snapshot, the order check and its timestamp.
            now = time.time()
            if expired := closed(now):
                return expired
            return receipt.snapshot(grant, paused, scene, feedback, nonce, now)

    async def review(call):
        nonlocal grant
        if not await owner(call):
            return {"result": "not_owner"}
        async with lock:
            if not is_lab():
                return {"result": "broker_mismatch"}
            if paused:
                return {"result": "paused"}
            plan = call.data["plan"]

            def closed():
                now = time.time()
                if reason := g.decline_without_reading(grant, plan, nonce, now):
                    return {"result": reason, "at": now}
                return None

            if refusal := closed():
                return refusal
            _, scene = await snapshot()
            # Manual input and expiry can also happen while the model loads.
            if refusal := closed():
                return refusal
            now = time.time()
            result = g.decide(grant, plan, nonce, scene, now)
            audit = dict(
                at=now,
                identity_changed=scene["model_changed"],
                live_binding=scene["epoch"],
                order=scene["order"],
                types={k: g.matches_sensor(k, scene["values"].get(k, {})) for k in g.SENSOR_TYPES},
                binding_since=order.since,
                units=scene["targets"],
                readings={
                    k: {"state": v["state"], "sampled": v["attributes"].get("sampled")}
                    for k, v in scene["values"].items()
                },
            )
            if (
                scene["epoch"] != grant["version"]
                or scene["model_changed"]
                or scene["ids"] != grant["ids"]
            ):
                # A refusal may explain the binding/version change. Do not
                # export observations or their timestamps from a different scope.
                audit.pop("readings")
                audit["order"] = {k: {"status": v["status"]} for k, v in scene["order"].items()}
                audit["units"] = [k for k in scene["targets"] if k == g.AC]
            if result != "accepted":
                if (
                    result
                    in (
                        "binding_changed",
                        "ambiguous_target",
                        "temperature_unknown",
                        "signal_type_changed",
                        "not_cold",
                        "not_empty",
                        "unit_not_off",
                        "expired",
                        "sample_conflict",
                        "late_sample",
                        "unconfirmed_sample",
                    )
                    and grant is not None
                ):
                    grant["stopped"] = result
                return {"result": result, **audit}
            # Reserve synchronously after reading the current HA state and
            # before the first await. An uncertain send consumes the attempt.
            grant.update(
                consumed=True,
                reserved=now,
                feedback_until=now + g.WINDOW,
                stop_clock=time.monotonic() + g.WINDOW,
            )
            cmd = dict(task=grant["task"], mode="heat", setpoint=26)
            try:
                await mqtt.async_publish(
                    hass, "omni_trial/" + nonce + "/cmd", json.dumps(cmd), qos=0, retain=False
                )
            except Exception:
                return {"result": "unknown", **audit}
            return {"result": "sent", **audit}

    async_register_admin_service(
        hass,
        DOMAIN,
        "control",
        control,
        vol.Schema(
            {
                vol.Required("task"): vol.All(str, vol.Match(r"^B[0-9]{3}$")),
                vol.Required("op"): vol.In(
                    (
                        "begin",
                        "confirm",
                        "pause",
                        "resume",
                        "takeover",
                        "cancel",
                        "revise",
                        "rebind",
                        "revoke",
                        "seal",
                    )
                ),
                vol.Optional("mode", default="observe"): vol.In(g.MODES),
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        "evidence",
        evidence,
        vol.Schema({vol.Required("task"): vol.All(str, vol.Match(r"^B[0-9]{3}$"))}),
        supports_response=SupportsResponse.ONLY,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        "review",
        review,
        vol.Schema({vol.Required("plan"): dict}),
        supports_response=SupportsResponse.ONLY,
    )
    return True
