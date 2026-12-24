"""The result observer cannot infer success from an unrelated last display."""

import unittest
from copy import deepcopy

from tools.bed_trial import gate as g
from tools.bed_trial import receipt
from tools.bed_trial.trace import finish, status_at


def sensor(key, value, *, cause="B001", stamp=110, target=26, serial=3):
    a = dict(cause=cause, sampled=stamp, reported=stamp + 1, serial=serial)
    native = None
    if key == g.AC:
        a.update(mode=value, temperature=target, setpoint=target, temperature_unit="°C")
    else:
        a["value"] = value
        if key == g.TEMP:
            native = "temperature"
            a.update(unit_of_measurement="°C", device_class=native)
    return dict(state=str(value), native_class=native, class_override=None, attributes=a)


class Outcome(unittest.TestCase):
    def setUp(self):
        ids = {k: "device-" + g.TAGS[k] for k in g.REQUIRED}
        registry = {k: [k.split(".")[0], "mqtt", g.scoped("sample", k)] for k in g.REQUIRED}
        self.grant = dict(
            task="B001",
            at=99,
            ids=ids,
            registry=registry,
            version=7,
            revision=5,
            consumed=True,
            stopped=None,
        )
        self.scene = dict(ids=deepcopy(ids), epoch=7, model_changed=False, targets=[g.AC], values={})
        self.cmd = dict(
            received=101, retained=False, command=dict(mode="heat", setpoint=26, task="B001")
        )
        self.order = receipt.ReceiptOrder(90)
        self.feed(g.TEMP, 26, cause="independent")
        self.feed(g.AC, "heat")
        self.feed(g.IR, "transmitted_only")

    def feed(self, key, value, **fields):
        row = sensor(key, value, **fields)
        self.scene["values"][key] = row
        a = row["attributes"]
        self.order.observe(key, a, a["reported"])

    def frame(self, at=130, **changes):
        return receipt.snapshot(
            self.grant | changes, False, self.scene, self.order, "sample", at
        ) | dict(at=at + 0.01)

    def trace(self, *frames):
        return status_at(list(frames), self.grant, "B001", self.cmd, 161)[0]

    def test_raw_receipt_needs_version_scope_and_consumed_task(self):
        valid = self.frame()
        self.assertNotIn(g.PIR, valid["states"])
        s = self.trace(valid)
        self.assertTrue(s["command"] and s["reached"] and s["matched"] and s["ir"])
        self.assertEqual(finish(s, 131, 161)["result"], "done")
        for k, v in (
            ("task", "B002"),
            ("version", True),
            ("version", 8),
            ("revision", 8),
            ("at", 100),
            ("live_binding", 8),
            ("consumed", False),
            ("consumed", 1),
            ("identity_changed", True),
            ("binding_since", 102),
            ("at", 130.1),
            ("binding_since", None),
        ):
            bad = deepcopy(valid)
            bad["proof"][k] = v
            state = self.trace(valid, bad)
            self.assertIn("stopped", state, k)
            self.assertIsNone(state["ir"])
            self.assertIsNone(state["matched"])
            self.assertIsNone(state["reached"])
            self.assertEqual(finish(state, 164, 161)["notices"], [])
        no_proof = deepcopy(valid)
        del no_proof["proof"]
        self.assertEqual(self.trace(no_proof)["stopped"], "unverified")

    def test_pause_revoke_and_manual_close_without_exposing_new_data(self):
        for reason in ("cancel", "revise", "pause", "rebind", "revoke", "takeover"):
            e = self.frame(stopped=reason)
            self.assertFalse(e["states"])
            self.assertFalse(e["proof"]["order"])
            self.assertIsNone(e["proof"]["binding_since"])
            end = finish(self.trace(e), 132, 161)
            self.assertEqual(end["result"], reason)
            self.assertIs(finish(self.trace(self.frame()), 170, 161, end), end)
            self.assertFalse(end["notices"])
        self.feed(g.AC, "off", cause="manual", stamp=113)
        self.assertFalse(self.frame(stopped="takeover")["states"])
        event = self.frame(stopped="takeover", manual=(113, 3))
        self.assertEqual(set(event["proof"]["order"]), {g.AC})
        self.assertEqual(set(event["states"]), {g.AC})
        self.assertTrue(self.trace(event)["device"]["manual"])
        self.feed(g.AC, "off", cause="manual", stamp=114)
        self.assertFalse(self.frame(stopped="takeover", manual=(113, 3))["states"])
        self.feed(g.AC, "heat", stamp=115)
        self.assertIsNone(self.trace(self.frame(stopped="takeover"))["device"])

    def test_registry_alias_and_missing_values_do_not_confirm_other_channels(self):
        for k, field in ((g.TEMP, "temperature"), (g.AC, "device"), (g.IR, "ir")):
            for bad in ("copied", "deleted", "serial", "reported", "assumed", "late", "time", "cursor"):
                e = self.frame()
                row = e["states"][k]
                match bad:
                    case "copied":
                        row["registry"] = self.grant["registry"][g.PIR]
                    case "deleted":
                        del e["states"][k]
                    case "serial":
                        row["attributes"]["serial"] = True
                    case "reported":
                        row["attributes"]["reported"] = 130.0001
                    case "assumed":
                        row["attributes"]["assumed_state"] = True
                    case "late":
                        e["proof"]["order"][k]["status"] = "late"
                    case "time":
                        e["proof"]["order"][k]["latest"] += 0.01
                    case "cursor":
                        del e["proof"]["order"][k]
                status = self.trace(e)
                self.assertIsNone(status[field], (k, bad))
                self.assertIsNotNone(status["ir" if k != g.IR else "device"])
        self.feed(g.TEMP, 26, cause="B001", stamp=126)
        self.assertIsNone(self.trace(self.frame())["reached"])

    def test_same_payload_with_different_cause_is_a_conflict(self):
        for k, v in ((g.TEMP, 26), (g.AC, "heat"), (g.IR, "transmitted_only")):
            self.feed(k, v, cause="B777", serial=4)
            e = self.frame()
            self.assertEqual(e["proof"]["order"][k]["status"], "conflict")
        self.assertEqual(
            self.trace(e),
            dict(command=True, ir=None, device=None, temperature=None, reached=None, matched=None),
        )

    def test_atomic_mqtt_claim_and_display_must_agree(self):
        for k, field in ((g.IR, "ir"), (g.AC, "device"), (g.TEMP, "temperature")):
            e = self.frame()
            a = e["states"][k]["attributes"]
            if k == g.AC:
                a["setpoint"] = 24
            elif k == g.TEMP:
                a["value"] = 22
            else:
                a["value"] = "output_level_only"
            self.assertIsNone(self.trace(e)[field])

    def test_late_conflict_echo_and_fresh_recovery(self):
        for k, bad, good, field in (
            (g.IR, "output_level_only", "transmitted_only", "ir"),
            (g.TEMP, 22, 26, "temperature"),
            (g.AC, "off", "heat", "device"),
        ):
            cause = "independent" if k == g.TEMP else "B001"
            self.feed(k, bad, stamp=118, cause=cause)
            self.feed(k, good, stamp=115, cause=cause)
            late = self.frame()
            self.assertEqual(late["proof"]["order"][k]["status"], "late")
            self.assertIsNone(self.trace(late)[field])
            self.feed(k, good, stamp=118, cause=cause)
            conflict = self.frame()
            self.assertEqual(conflict["proof"]["order"][k]["status"], "conflict")
            self.assertIsNone(self.trace(conflict)[field])
            for j in (10, 11):
                self.feed(k, good, stamp=120, cause=cause, serial=j)
                now = self.frame()
                self.assertEqual(now["proof"]["order"][k]["status"], "current")
                self.assertIsNotNone(self.trace(now)[field])

    def test_unbinding_and_return_do_not_revive_a_task(self):
        self.scene["epoch"] += 2
        e = self.frame()
        self.assertFalse(e["states"])
        self.assertEqual(self.trace(e)["stopped"], "binding_changed")
        self.scene["epoch"] -= 2
        self.scene["ids"][g.TEMP] = "another-meter"
        self.assertFalse(self.frame()["states"])

    def test_late_recovery_cannot_amend_unknown_or_repeat_local_notice(self):
        self.feed(g.TEMP, 22, cause="independent", stamp=110)
        first = self.frame()
        self.feed(g.TEMP, 26, cause="independent", stamp=130)
        last = self.frame(at=161)
        status = self.trace(first, last)
        self.assertTrue(status["matched"])
        self.assertIsNone(status["reached"])
        end = finish(status, last["at"], 161)
        self.assertEqual(end["result"], "room_unknown")
        self.assertEqual(len(end["notices"]), 1)
        self.assertTrue(end["notices"][0]["local_only"])
        self.assertIs(finish(status, 200, 161, end), end)
