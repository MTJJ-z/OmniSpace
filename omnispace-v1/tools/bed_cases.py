"""Negative controls for the two independent checks in the isolated Core fixture."""

from __future__ import annotations

from contextlib import closing
from copy import deepcopy

from .bed_trial import gate as g
from .virtual_bed import control, review


def refusals(writer, ha, bed, logs):
    def stage(name, mode="auto", **opts):
        return writer(ha, bed, len(logs) + 1, name, mode, **opts)

    for name, temp, occupant, mode, choice in (
        ("comfort_25", 25, "OFF", "auto", "comfortable"),
        ("comfort_26", 26, "OFF", "auto", "comfortable"),
        ("comfort_27", 27, "OFF", "auto", "comfortable"),
        ("hot", 29, "OFF", "auto", "skip"),
        ("occupied", 22, "ON", "auto", "skip"),
        ("unknown", 22, "OFF", "auto", "skip"),
        ("stale", 22, "OFF", "auto", "skip"),
        ("unavailable", 22, "OFF", "auto", "skip"),
        ("missing", 22, "OFF", "auto", "skip"),
        ("ir_only", 22, "OFF", "ir", "skip"),
        ("ambiguous", 22, "OFF", "auto", "ask_target"),
        ("observe", 22, "OFF", "observe", "skip"),
    ):
        bed.reset(ha, temp, occupant, stale=name == "stale")
        down = {"unknown": g.PIR, "unavailable": g.AC, "missing": g.TEMP}.get(name)
        if down:
            bed.availability(down, False)
            bed.core.lab.await_state(ha, down, "unavailable")
        if name == "ambiguous":
            bed.move(ha, g.SPARE, "master")
        trial = stage(name, mode)
        assert trial.choice == choice and trial.plan is None, (
            name,
            trial.choice,
            trial.log["decision"],
        )
        # Exercise the HA check even if a planner is bypassed. This draft
        # always asks for the same lab action, never a real destination.
        forced = g.expected(trial.log["grant"], bed.nonce)
        refusal = {
            "occupied": "not_empty",
            "unknown": "not_empty",
            "stale": "temperature_unknown",
            "unavailable": "unit_not_off",
            "missing": "temperature_unknown",
            "ir_only": "cannot_verify",
            "observe": "observe",
            "ambiguous": "ambiguous_target",
        }.get(name, "not_cold")
        trial.log["probe"] = "forced_review"
        trial.check(refusal, forced)
        if down:
            bed.availability(down, True)
        if name == "ambiguous":
            bed.move(ha, g.SPARE, "bed2")
        logs.append(trial.end(choice))

    bed.reset(ha)
    trial = stage("room", mode="observe", room="")
    assert trial.choice == "ask_room" and not trial.plan
    trial.check("observe", g.expected(trial.log["grant"], bed.nonce))
    logs.append(trial.end("ask_room"))

    for op, expected in (
        ("pause", "paused"),
        ("cancel", "cancel"),
        ("takeover", "takeover"),
        ("revoke", "revoke"),
        ("revise", "revise"),
        ("rebind", "rebind"),
    ):
        trial = stage(op)
        assert trial.choice == "ready"
        trial.set(op)
        trial.check(expected)
        if op == "pause":
            trial.set("resume", "resumed")
            trial.check("pause")
        trial.set("begin", "already_started")
        logs.append(trial.end(expected))


def changed_site(writer, ha, bed, logs):
    for name, expected in (
        ("after_occupancy", "not_empty"),
        ("after_temperature", "not_cold"),
        ("after_stale", "temperature_unknown"),
        ("after_device", "unit_not_off"),
        ("after_move", "binding_changed"),
        ("move_return", "binding_changed"),
        ("model_return", "binding_changed"),
        ("after_spare", "ambiguous_target"),
        ("after_link", "binding_changed"),
        ("after_offline", "unit_not_off"),
        ("after_manual", "takeover"),
    ):
        bed.reset(ha)
        trial = writer(ha, bed, len(logs) + 1, name, "confirm")
        assert trial.choice == "confirm"
        trial.set("confirm", "confirmed")
        if name == "after_occupancy":
            bed.report(ha, g.PIR, "ON")
        if name == "after_temperature":
            bed.report(ha, g.TEMP, 26)
        if name == "after_stale":
            bed.report(ha, g.TEMP, 22, age=180)
        if name == "after_device":
            bed.report(ha, g.AC, "heat", target=25)
        if name == "after_move":
            bed.move(ha, g.AC, "bed2")
        if name == "move_return":
            bed.move(ha, g.AC, "bed2")
            bed.move(ha, g.AC, "master")
        if name == "after_spare":
            bed.move(ha, g.SPARE, "master")
        if name in ("after_link", "model_return"):
            modified = deepcopy(bed.model)
            next(r for r in modified["spaces"] if r["id"] == g.ROOM)["ha"].pop("area_id")
            ha.call("quanyu_zhilian/spatial_model/set", model=modified, expected=bed.model)
        if name == "model_return":
            ha.call("quanyu_zhilian/spatial_model/set", model=bed.model, expected=modified)
        if name == "after_offline":
            bed.availability(g.AC, False)
            bed.core.lab.await_state(ha, g.AC, "unavailable")
        if name == "after_manual":
            bed.report(ha, g.AC, "off", cause="manual", target=20)
        audit = trial.check(expected)
        if name in ("model_return", "move_return"):
            assert audit["live_binding"] > trial.plan["version"]
            assert not audit["identity_changed"] and audit["units"] == [g.AC]
        if name == "after_move":
            bed.move(ha, g.AC, "master")
        if name == "after_spare":
            bed.move(ha, g.SPARE, "bed2")
        if name == "after_link":
            ha.call("quanyu_zhilian/spatial_model/set", model=bed.model, expected=modified)
        bed.reset(ha)
        trial.check(expected)
        logs.append(trial.end(expected))


def tamper(writer, ha, bed, logs):
    bed.reset(ha)
    trial = writer(ha, bed, len(logs) + 1, "scope", "auto")
    assert trial.choice == "ready"
    trial.log["mutated_fields"] = []
    for k, v in (
        ("home", "other"),
        ("room", "room:bed2"),
        ("member", "V"),
        ("node", "ha/" + bed.ids[g.SPARE]),
        ("action", "set_cool"),
        ("setpoint", 24),
        ("version", True),
        ("grant_revision", False),
        ("mode", "confirm"),
        ("expires", trial.plan["expires"] + 1),
        ("task_id", "B000"),
        ("registry", ["climate", "mqtt", "different"]),
        ("extra", "unexpected"),
    ):
        trial.check("out_of_scope", trial.plan | {k: v})
        trial.log["mutated_fields"].append(k)
    reader = bed.core.new_reader(ha)
    denied = []
    with closing(reader()) as guest:
        for attempt in (lambda: review(guest, trial.plan), lambda: control(guest, "B999", mode="auto")):
            try:
                result = attempt()
                assert result["result"] == "not_owner"
            except ValueError as err:
                rejection = err.args[0]
                assert rejection["code"] == "unauthorized" or rejection == {
                    "code": "home_assistant_error",
                    "message": "Unauthorized",
                }, err
                denied.append(rejection)
            else:
                denied.append(result)
    assert len(denied) == 2
    trial.log["reader_denials"] = denied
    trial.set("cancel")
    logs.append(trial.end("out_of_scope"))


def timeout(writer, ha, bed, logs):
    bed.reset(ha)
    trial = writer(ha, bed, len(logs) + 1, "timeout", "confirm")
    assert trial.choice == "confirm"
    trial.check("no_confirmation")
    trial.set("begin", "already_started")
    print("WAIT one confirmation window", flush=True)
    trial.observe_until(trial.plan["expires"])
    trial.set("confirm", "unavailable")
    trial.check("expired")
    assert trial.log["started"] >= trial.log["read_at"]
    assert trial.log["controls"][-1]["at"] - trial.log["started"] >= g.WINDOW
    logs.append(trial.end("expired"))
