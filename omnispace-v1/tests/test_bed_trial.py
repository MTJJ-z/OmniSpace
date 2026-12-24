"""Unit checks for the optional isolated fixture, with no Home Assistant installation."""

import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, call

from tools.bed_trial import _runtime
from tools.bed_trial import gate as g
from tools.bed_trial.receipt import ReceiptOrder, snapshot
from tools.bed_trial.trace import classify, finish, status_at
from tools.isolated import confirm_loopback


def reading(key, value, **fields):
    return dict(
        state=value,
        device=g.TAGS[key],
        verified=True,
        native_class={g.TEMP: "temperature", g.PIR: "occupancy"}.get(key),
        class_override=None,
        attributes=dict(
            sampled=100,
            reported=101,
            cause="B001",
            device_class={g.TEMP: "temperature", g.PIR: "occupancy"}.get(key),
        )
        | fields,
    )


class Gate(unittest.TestCase):
    def setUp(self):
        self.ids = {k: g.TAGS[k] for k in g.REQUIRED}
        self.grant = dict(
            task="B001",
            at=101,
            expires=161,
            ids=self.ids,
            mode="auto",
            revision=1,
            version=1,
            stopped=None,
            consumed=False,
            ack=None,
        )
        self.values = {
            g.AC: reading(
                g.AC,
                "off",
                mode="off",
                temperature=20,
                setpoint=20,
                temperature_unit="°C",
                hvac_modes=["heat", "off"],
            ),
            g.TEMP: reading(g.TEMP, "22", unit_of_measurement="°C"),
            g.PIR: reading(g.PIR, "off"),
            g.IR: reading(g.IR, "idle"),
        }
        self.scene = dict(
            model_changed=False, ids=deepcopy(self.ids), targets=[g.AC], values=self.values, epoch=1
        )
        self.values[g.PIR]["attributes"].update(value="OFF", serial=1)
        self.values[g.TEMP]["attributes"].update(value=22, serial=2)
        self.values[g.AC]["attributes"]["serial"] = 3
        self.order = g.SampleOrder()
        for key, row in self.values.items():
            self.order.observe(key, row["attributes"], 101)
        self.scene["order"] = self.order.check(self.values)
        self.plan = g.expected(self.grant, "test")
        self.cmd = {
            "retained": False,
            "received": 99,
            "command": {"task": "B001", "mode": "heat", "setpoint": 26},
        }

    def result(self, now=110):
        return g.decide(self.grant, self.plan, "test", self.scene, now)

    def test_out_of_order_or_conflict_must_not_use_last_arrival(self):
        for key, change in [
            (g.TEMP, {"value": 27}),
            (g.PIR, {"value": "ON"}),
            (g.AC, {"mode": "heat", "setpoint": 26}),
        ]:
            with self.subTest(key=key):
                row = self.values[key]
                attrs = row["attributes"]
                book = g.SampleOrder()
                book.observe(key, attrs | change | {"sampled": 105}, 106)
                book.observe(key, attrs, 107)
                self.scene["order"] = self.order.check(self.values)
                self.scene["order"][key] = book.inspect(key, row)
                self.assertEqual(self.result(), "late_sample")
                tied = dict(row, attributes=attrs | {"sampled": 105, "reported": 108})
                for _ in range(3):
                    book.observe(key, tied["attributes"], 108)
                    self.scene["order"][key] = book.inspect(key, tied)
                    self.assertEqual(self.result(), "sample_conflict")
                later = dict(row, attributes=attrs | {"sampled": 108, "reported": 109})
                self.assertEqual(book.inspect(key, later)["status"], "unseen")
                book.observe(key, later["attributes"], 109)
                self.assertEqual(book.inspect(key, later)["status"], "current")

    def test_no_reliable_observation_sequence_is_not_a_grant(self):
        valid = self.scene.pop("order")
        self.assertEqual(self.result(), "unconfirmed_sample")
        for status, stamp in (
            ("current", 99),
            ("current", True),
            ("inconsistent", 100),
            ("unseen", None),
        ):
            self.scene["order"] = valid | {g.PIR: dict(status=status, latest=stamp)}
            self.assertEqual(self.result(), "unconfirmed_sample")

    def test_contradictory_attributes_do_not_override_state(self):
        for key, change in [
            (g.TEMP, {"value": True}),
            (g.PIR, {"value": "ON"}),
            (g.AC, {"mode": "heat"}),
            (g.AC, {"setpoint": 25}),
            (g.PIR, {"serial": False}),
        ]:
            with self.subTest(key=key):
                row = deepcopy(self.values[key])
                row["attributes"].update(change)
                tracker = g.SampleOrder()
                tracker.observe(key, row["attributes"], 101)
                self.assertEqual(tracker.inspect(key, row)["status"], "inconsistent")

    def test_reject_wrong_effective_or_native_signal_even_with_confirmed_plan(self):
        for key, invalid in ((g.PIR, "motion"), (g.TEMP, "humidity")):
            for source, field, value in (
                ("attributes", "device_class", invalid),
                ("attributes", "device_class", None),
                ("attributes", "state_class", "total_increasing"),
                ("entry", "native_class", invalid),
                ("entry", "native_class", None),
                ("entry", "class_override", invalid),
            ):
                with self.subTest(key=key, field=field, value=value):
                    scene = deepcopy(self.scene)
                    row = scene["values"][key]
                    target = row["attributes"] if source == "attributes" else row
                    target[field] = value
                    self.assertEqual(
                        g.decide(self.grant, self.plan, "test", scene, 110), "signal_type_changed"
                    )
        self.values[g.PIR]["class_override"] = "occupancy"
        self.values[g.TEMP]["attributes"]["state_class"] = "measurement"
        self.assertEqual(self.result(), "accepted")

    def test_cumulative_or_wrong_quantity_is_not_independent_temperature(self):
        sensor = self.values[g.TEMP]
        sensor["state"] = "26"
        sensor["attributes"]["state_class"] = "total"
        self.assertIsNone(self.observe()["reached"])
        sensor["attributes"]["state_class"] = None
        sensor["native_class"] = "humidity"
        self.assertIsNone(self.observe()["temperature"])
        sensor["native_class"] = "temperature"
        sensor["attributes"].pop("device_class")
        self.assertIsNone(self.observe()["temperature"])

    def test_only_new_acquisitions_after_registration_epoch(self):
        self.order.rebind(106)
        for key in g.ORDERED:
            row = self.values[key]
            self.order.observe(key, row["attributes"], 107)
            self.assertEqual(self.order.inspect(key, row)["status"], "previous_binding")
            fresh = dict(row, attributes=row["attributes"] | {"sampled": 106.0001, "reported": 109})
            self.order.observe(key, fresh["attributes"], 109)
            self.assertEqual(self.order.inspect(key, fresh)["status"], "current")
            self.values[key] = fresh
            self.scene["order"] = self.order.check(self.values)
            self.assertEqual(
                self.result(), "accepted" if key == g.ORDERED[-1] else "unconfirmed_sample"
            )
        self.order.rebind(110)
        self.scene["order"] = self.order.check(self.values)
        self.assertEqual(self.result(), "unconfirmed_sample")

    def test_invalid_clocks_do_not_poison_current_sample(self):
        row = self.values[g.TEMP]
        for t in (True, float("inf"), float("nan"), 10**500, None, -1, 110, "110"):
            attrs = row["attributes"] | {"sampled": t}
            self.order.observe(g.TEMP, attrs, 104)
            self.assertFalse(g.trusted_state(dict(row, attributes=attrs), 110))
        self.assertEqual(self.order.inspect(g.TEMP, row)["status"], "current")

    def test_only_confirm_checked_loopback_config(self):
        current = {"server_host": ["127.0.0.1"], "server_port": 4510, "error": None}
        pending = dict(pending=current, active_config_type="pending")
        stable = dict(pending=None, active_config_type="stable", stable=current, revert_at=None)
        ha = Mock()
        ha.call.side_effect = [pending, None, stable, stable]
        self.assertEqual(confirm_loopback(ha, 4510), "pending")
        self.assertEqual(confirm_loopback(ha, 4510), "stable")
        self.assertEqual(
            ha.call.call_args_list,
            [
                call("http/config"),
                call("http/config/promote"),
                call("http/config"),
                call("http/config"),
            ],
        )
        for change in (
            dict(server_host=["0.0.0.0"]),
            dict(server_host=["127.0.0.1", "::"]),
            dict(server_port=5000),
            dict(error="bad"),
        ):
            ha = Mock()
            ha.call.return_value = pending | dict(pending=current | change)
            with self.assertRaises(RuntimeError):
                confirm_loopback(ha, 4510)
            ha.call.assert_called_once_with("http/config")

    def test_no_live_service_outside_test_harness(self):
        self.assertIsNone(_runtime(Path("/tmp/other-home")))
        self.assertIsNone(_runtime(Path("/tmp/omnispace-lab-test")))
        self.assertEqual(g.decide(None, self.plan, "test", self.scene, 103), "not_armed")

    def test_binding_epoch_and_one_shot(self):
        self.assertEqual(self.result(), "accepted")
        self.scene["epoch"] += 2
        self.assertEqual(self.result(), "binding_changed")
        self.scene["epoch"] = 1
        self.scene["model_changed"] = True
        self.assertEqual(self.result(), "binding_changed")
        self.scene["model_changed"] = False
        self.scene["targets"].append(g.SPARE)
        self.assertEqual(self.result(), "ambiguous_target")
        self.scene["targets"].pop()
        self.grant["consumed"] = True
        self.assertEqual(self.result(), "duplicate")
        self.grant["stopped"] = "takeover"
        self.assertEqual(self.result(), "takeover")

    def test_checked_scope_for_auto_and_confirm(self):
        self.assertEqual(self.result(160), "accepted")
        self.assertEqual(self.result(161), "expired")
        for k, v in (
            ("setpoint", 26.0),
            ("version", True),
            ("grant_revision", True),
            ("task_id", "B002"),
            ("home", "other"),
            ("member", "V"),
            ("topic", "extra"),
        ):
            self.assertEqual(
                g.decide(self.grant, self.plan | {k: v}, "test", self.scene, 102), "out_of_scope"
            )
        self.grant["mode"] = self.plan["mode"] = "confirm"
        self.assertEqual(self.result(), "no_confirmation")
        self.grant["ack"] = dict(task="B001", revision=1, version=1, at=111, by="U")
        self.assertEqual(self.result(), "no_confirmation")
        self.assertEqual(self.result(111), "accepted")
        self.grant["ack"]["by"] = "V"
        self.assertEqual(self.result(111), "no_confirmation")
        self.grant["mode"] = self.plan["mode"] = "other"
        self.assertEqual(self.result(), "out_of_scope")

    def test_no_shortened_fractional_confirmation(self):
        start = 101.967
        self.grant.update(at=start, expires=start + 60, mode="confirm")
        self.plan = g.expected(self.grant, "test")
        self.grant["ack"] = dict(task="B001", revision=1, version=1, at=start + 59.8, by="U")
        self.assertEqual(self.result(start + 59.9), "accepted")
        self.assertEqual(self.result(start + 60), "expired")

    def test_no_diagnostic_read_without_live_scope(self):
        def decline(plan=None, at=106):
            return g.decline_without_reading(
                self.grant, self.plan if plan is None else plan, "test", at
            )

        self.assertIsNone(decline())
        for k in (
            "cancel",
            "pause",
            "takeover",
            "revoke",
            "revise",
            "rebind",
            "sample_conflict",
            "not_cold",
            "binding_changed",
        ):
            self.grant["stopped"] = k
            self.assertEqual(decline(), k)
        self.grant["stopped"] = None
        self.assertEqual(decline({"task_id": "B000"}), "out_of_scope")
        for k, bad in (("member", "V"), ("task_id", "B000"), ("version", True), ("setpoint", 24)):
            self.assertEqual(decline(self.plan | {k: bad}), "out_of_scope")
        self.assertEqual(decline(at=self.grant["expires"]), "expired")
        self.grant["consumed"] = True
        self.assertEqual(decline(at=self.grant["expires"]), "duplicate")
        self.assertEqual(decline(at=106), "duplicate")
        self.assertEqual(g.decline_without_reading(None, self.plan, "test", 106), "not_armed")

    def test_changed_data_after_plan(self):
        for key in (g.TEMP, g.AC, g.PIR):
            for k, v in (
                ("sampled", None),
                ("sampled", float("nan")),
                ("sampled", 120),
                ("reported", 120),
                ("reported", 99),
                ("assumed_state", True),
                ("restored", True),
            ):
                scene = deepcopy(self.scene)
                scene["values"][key]["attributes"][k] = v
                self.assertNotEqual(g.decide(self.grant, self.plan, "test", scene, 110), "accepted")
        self.values[g.AC]["attributes"]["temperature_unit"] = "°F"
        self.assertEqual(self.result(), "cannot_verify")
        self.values[g.AC]["attributes"]["temperature_unit"] = "°C"
        self.values[g.TEMP]["state"] = "26"
        self.assertEqual(self.result(), "not_cold")
        self.values[g.TEMP]["state"] = "22"
        self.values[g.PIR]["state"] = "unknown"
        self.assertEqual(self.result(), "not_empty")
        self.values[g.PIR]["state"] = "off"
        self.assertEqual(self.result(), "accepted")

    def observe(self):
        return classify(self.values, self.ids, "B001", self.cmd, 102)

    def test_ir_only_environment_only_and_mismatches(self):
        self.values[g.AC]["attributes"]["cause"] = "fixture"
        self.values[g.IR]["state"] = "transmitted_only"
        self.assertEqual(self.observe()["ir"], "transmitted_only")
        self.assertIsNone(self.observe()["device"])
        self.values[g.TEMP]["state"] = "26"
        self.assertTrue(self.observe()["reached"])
        self.assertIsNone(self.observe()["matched"])
        self.values[g.AC] = reading(
            g.AC, "heat", mode="heat", setpoint=26, temperature=26, temperature_unit="°C"
        )
        self.assertTrue(self.observe()["matched"])
        self.assertEqual(finish(self.observe(), 102, 120)["result"], "done")
        for key, val in (
            ("cause", "B000"),
            ("sampled", 99),
            ("assumed_state", True),
            ("temperature", 24),
            ("reported", 108),
        ):
            previous = self.values[g.AC]["attributes"].copy()
            self.values[g.AC]["attributes"][key] = val
            self.assertIsNone(self.observe()["device"])
            self.values[g.AC]["attributes"] = previous
        self.values[g.AC]["attributes"].update(temperature=25, setpoint=25)
        self.assertFalse(self.observe()["matched"])
        self.assertEqual(finish(self.observe(), 102, 120)["result"], "mismatch")
        self.values[g.TEMP]["device"] = "unit"
        self.assertIsNone(self.observe()["temperature"])
        self.cmd["retained"] = True
        with self.assertRaises(ValueError):
            self.observe()

    def event(self, states, at):
        self.grant.update(
            at=98,
            consumed=True,
            registry={k: [k.split(".")[0], "mqtt", g.scoped("test", k)] for k in g.REQUIRED},
        )
        book = ReceiptOrder(90)
        for key, row in states.items():
            book.observe(key, row["attributes"], row["attributes"]["reported"])
        frame = snapshot(self.grant, False, self.scene | {"values": states}, book, "test", at)
        return dict(at=at, **frame)

    def test_receipt_after_deadline_is_audit_only(self):
        early = deepcopy(self.values)
        early[g.AC]["attributes"]["cause"] = "initial"
        early[g.TEMP]["attributes"]["sampled"] = 95
        self.values[g.AC] = reading(
            g.AC, "heat", mode="heat", temperature=26, setpoint=26, temperature_unit="°C"
        )
        self.values[g.TEMP] = reading(g.TEMP, "26", unit_of_measurement="°C")
        self.values[g.TEMP]["attributes"].update(value=26, serial=5, cause="independent")
        self.values[g.AC]["attributes"].update(serial=6)
        # The late message even claims an early timestamp. Only its receipt counts.
        for at in (120.0001, 121):
            events = [self.event(early, 105), self.event(self.values, at)]
            status, source = status_at(events, self.grant, "B001", self.cmd, 120)
            self.assertEqual(source, 105)
            self.assertIsNone(status["matched"])
            self.assertIsNone(status["reached"])
            self.assertEqual(finish(status, at, 120)["result"], "response_unknown")
        status, source = status_at([self.event(self.values, 120)], self.grant, "B001", self.cmd, 120)
        self.assertEqual(source, 120)
        self.assertEqual(finish(status, 120, 120)["result"], "done")
        status, source = status_at([self.event(self.values, 121)], self.grant, "B001", self.cmd, 120)
        self.assertIsNone(source)
        self.assertIsNone(status["matched"])

    def test_overdue_record_is_local_and_final(self):
        self.values[g.AC]["attributes"]["cause"] = "other"
        status = self.observe()
        self.assertIsNone(finish(status, 102, 120))
        report = finish(status, 120, 120)
        self.assertIs(finish(status | {"matched": True, "reached": True}, 121, 120, report), report)
        self.assertEqual(report["result"], "response_unknown")
        self.assertEqual(len(report["notices"]), 1)
        self.assertIs(report["notices"][0]["local_only"], True)
        self.assertEqual(finish(status | {"matched": True}, 121, 120)["result"], "not_reached")
