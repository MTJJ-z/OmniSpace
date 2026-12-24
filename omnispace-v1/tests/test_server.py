import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock

from omni.store import Gone, StaleRequest, Store
from omni.web import Simulator


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.db"
        self.time = Mock(return_value=100)
        self.store = Store(self.path, self.time)
        self.sid = self.store.create()

    def act(self, rev, action, **payload):
        return self.store.perform(self.sid, "bedroom", rev, action, payload)

    def test_competing_tabs_and_invalid_inputs(self):
        self.act(0, "configure", permission="auto")

        def click(_):
            try:
                return self.act(1, "start")["revision"]
            except StaleRequest:
                return "ignored"

        with ThreadPoolExecutor(6) as pool:
            r = list(pool.map(click, range(12)))
        self.assertEqual(r.count(2), 1)
        self.assertEqual(r.count("ignored"), 11)
        self.assertEqual(self.store.export(self.sid)["state"]["bedroom"]["lock"]["sent"], ["S001"])
        with self.assertRaises(ValueError):
            self.act(2, "meter", task="S001", value=170)
        self.assertEqual(self.store.read(self.sid)["revision"], 2)
        self.assertEqual(self.store.read(self.sid)["evidence"]["temperature"]["value"], 22)

    def test_reopen_and_erase(self):
        self.act(0, "configure", permission="auto")
        self.act(1, "start")
        self.act(2, "speed", task="S001", value=60)
        self.store = Store(self.path, self.time)
        r = self.store.read(self.sid)
        self.assertEqual(r["task"]["phase"], "interrupted")
        self.assertEqual(r["speed"], 0)
        with self.assertRaises(StaleRequest):
            self.act(3, "start")
        self.act(4, "start")
        self.assertEqual(self.store.export(self.sid)["state"]["bedroom"]["lock"]["sent"], ["S001"])
        self.act(5, "wipe")
        with self.assertRaises(Gone):
            self.store.read(self.sid)
        self.assertNotIn(b"S001/heat", self.path.read_bytes())

    def test_timer_without_open_view(self):
        self.act(0, "configure", permission="auto")
        self.act(1, "start")
        self.act(2, "speed", task="S001", value=30)
        self.time.return_value = 100.5
        self.store.tick()
        self.assertTrue(self.store.read(self.sid)["task"]["device"]["matched"])
        self.time.return_value = 139
        self.store.tick()
        r = self.store.read(self.sid)
        self.assertEqual(r["speed"], 0)
        self.assertEqual(r["task"]["phase"], "done")
        self.time.return_value = 200000
        self.store.tick()
        with self.assertRaises(Gone):
            self.store.read(self.sid)

    def test_timeout_checked_on_write(self):
        self.act(0, "configure", permission="confirm")
        self.act(1, "start")
        self.act(2, "speed", task="S001", value=1)
        self.time.return_value = 160
        with self.assertRaises(ValueError):
            self.act(3, "confirm", task="S001", member="U")
        self.assertEqual(self.store.read(self.sid)["task"]["phase"], "expired")
        self.assertIsNone(self.store.read(self.sid)["task"]["command"])


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server = Simulator(("127.0.0.1", 0), Store(Path(cls.tmp.name) / "test.db"))
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join()
        cls.tmp.cleanup()

    def call(self, path, code=200, body=None, sid=None, mime="application/json"):
        client = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            method = "GET" if body is None else "POST"
            headers = {"Content-Type": mime}
            if sid:
                headers["X-Omni-Session"] = sid
            client.request(method, path, json.dumps(body) if body is not None else None, headers)
            r = client.getresponse()
            data = r.read()
            self.assertEqual(r.status, code, (path, data[:160]))
            if r.headers.get_content_type() == "application/json":
                self.assertEqual(r.getheader("Cache-Control"), "no-store")
                return json.loads(data)
            return data
        finally:
            client.close()

    def test_batch_retries_and_clock_boundary_through_sqlite(self):
        for age in (120, 121):
            sid = self.call("/api/new", 201, {})["session"]
            other = self.call("/api/new", 201, {})["session"]

            def op(rev, action, code=200, session=sid, **kwargs):
                data = dict(screen="bedroom", revision=rev, action=action, payload=kwargs)
                return self.call("/api/action", code, data, session)

            op(0, "configure", permission="auto", response="manual")
            start = op(1, "start")
            payload = dict(task="S001", channel="device", pattern="late")
            op(2, "probe", 400, **payload, home="elsewhere")
            op(2, "probe", 400, **(payload | {"task": "S002"}))
            current = op(2, "probe", **payload)
            self.assertEqual(current["now"], start["now"] + 2)
            self.assertEqual(current["device_state"]["reason"], "late")
            op(2, "probe", 409, **payload)
            self.assertEqual(current, self.call("/api/bedroom", sid=sid))
            self.assertIsNone(self.call("/api/bedroom", sid=other)["task"])
            fresh = op(3, "report", task="S001")
            op(4, "advance", task="S001", seconds=age - 2)
            checked = op(5, "probe", task="S001", channel="meter", pattern="echo")
            self.assertEqual(checked["now"] - fresh["now"], age)
            self.assertEqual(checked["task"]["phase"], "done" if age == 120 else "tracking")
            if age == 121:
                self.assertEqual(checked["device_state"]["reason"], "stale")
                op(6, "cancel", task="S001")
                op(7, "probe", 400, **payload)
            record = self.call("/api/record", sid=sid)["state"]["bedroom"]
            self.assertEqual(record["lock"]["sent"], ["S001"])
            self.assertEqual(sum(r["kind"] == "probe" for r in record["task"]["events"]), 2)

    def test_equal_budget_reports_are_isolated(self):
        sid = self.call("/api/new", 201, {})["session"]
        before = self.call("/api/record", sid=sid)
        for path in ("new", "null/repeat", "busy/step/linear/5/1"):
            url = "/api/budget/" + path
            self.call(url, 410)
            self.assertTrue(self.call(url, sid=sid)["synthetic"])
        self.call("/api/budget/new/cases", 400, sid=sid)
        self.call("/api/budget/new/step/linear/1/1", 404, {}, sid)
        self.assertEqual(before, self.call("/api/record", sid=sid))

    def test_d2_is_a_separate_read_only_lab(self):
        sid = self.call("/api/new", 201, {})["session"]
        self.call("/api/d2", 410)
        before = self.call("/api/record", sid=sid)
        data = dict(
            item=4,
            prior=[],
            gate="open",
            arm="linear",
            peer="agent",
            choice="quiet",
            minute=4319,
            compare=False,
        )
        path = "/api/d2/play"
        self.call(path, 410, data)
        self.assertEqual(self.call("/api/d2", sid=sid)["examples"], 160)
        self.assertIsNone(self.call(path, 200, data, sid)["record"]["feedback"])
        self.call(path, 400, data | {"compare": True}, sid)
        final = self.call(path, 200, data | {"minute": 4320, "compare": True}, sid)
        self.assertEqual(final["record"]["feedback"]["hour"], 72)
        self.assertEqual(final["commands"] + final["sent"], 0)
        self.assertIn("pair", final)
        self.call("/api/d2/cases", 400, sid=sid)
        self.assertEqual(self.call("/api/d2/test_new", sid=sid)["observed"]["homes"], 6400)
        self.assertEqual(before, self.call("/api/record", sid=sid))

    def test_download_uses_server_cursor_and_rejects_stale_exports(self):
        sid = self.call("/api/new", 201, {})["session"]
        req = {"screen": "replay", "revision": 0}
        self.call("/api/revision", 410)
        self.assertEqual(self.call("/api/revision", sid=sid), {"revision": 0})
        self.call("/api/export", 410, req)
        base = self.call("/api/export", 200, req, sid)
        self.assertEqual(set(base["state"]), {"replay"})
        for changed in (
            {"screen": None},
            {"screen": "all"},
            {"screen": "lab"},
            {"member": "V"},
            {"version": 0},
            {"revision": False},
            {"revision": 0.0},
            {"revision": None},
            {"at": 1},
        ):
            self.call("/api/export", 400, req | changed, sid)
        self.call(
            "/api/action",
            200,
            req | dict(action="save", payload={"explicit": True, "value": "remind10"}),
            sid,
        )
        self.call("/api/export", 409, req, sid)
        current = self.call("/api/export", 200, req | {"revision": 1}, sid)
        self.assertEqual(current["state"]["replay"]["memory"]["preference"]["value"], "remind10")
        self.assertEqual(set(self.call("/api/record", sid=sid)["state"]), {"bedroom"})
        self.call(
            "/api/action", 200, req | dict(action="focus", revision=1, payload={"member": "V"}), sid
        )
        self.assertEqual(self.call("/api/revision", sid=sid), {"revision": 2})
        self.call("/api/export", 409, req | {"revision": 1}, sid)
        other = self.call("/api/export", 200, req | {"revision": 2}, sid)
        self.assertNotIn("remind10", json.dumps(other))
        self.assertEqual(other["state"]["replay"]["member"], "V")
        self.call("/api/action", 200, req | dict(action="wipe", revision=2, payload={}), sid)
        self.call("/api/export", 410, req | {"revision": 2}, sid)
        self.call("/api/revision", 410, sid=sid)

    def test_isolated_state_and_path_allowlist(self):
        sid = self.call("/api/new", 201, {})["session"]
        other = self.call("/api/new", 201, {})["session"]
        body = dict(screen="bedroom", action="start", revision=0, payload={})
        self.call("/api/action", 410, body)
        self.call("/api/action", 410, body, "x" * 43)
        self.call("/api/action", 400, body, sid, "text/plain")
        first = self.call("/api/action", 200, body, sid)
        self.assertEqual(first["task"]["phase"], "skip")
        self.call("/api/action", 409, body, sid)
        self.assertIsNone(self.call("/api/bedroom", sid=other)["task"])
        self.assertEqual(self.call("/api/record", sid=sid)["state"]["bedroom"]["task"], first["task"])
        self.assertTrue(self.call("/api/health")["isolated"])
        self.assertGreater(len(self.call("/api/graph", sid=sid)["nodes"]), 50)
        for path in (
            "/.git/config",
            "/assets/../start.py",
            "/assets/../web/index.html",
            "/assets/%2E%2E%2Fomni/web.py",
            "/spatial/../__init__.py",
            "/api/ha",
            "/.local/sessions.sqlite3",
        ):
            self.call(path, 404)
        self.assertIn("spaces", self.call("/api/model"))
        self.assertGreater(len(self.call("/spatial/three.module.js")), 300000)

    def test_object_routes_scope_cut_and_revision_to_a_single_view(self):
        s = self.call("/api/new", 201, {})["session"]
        for path in ("/api/graph", "/api/watch-graph"):
            self.call(path, 410)
            self.call(path, 404, {}, s)

        def read():
            return self.call("/api/watch-graph", sid=s)

        def edit(revision, action, **payload):
            return self.call(
                "/api/action",
                200,
                dict(screen="replay", action=action, payload=payload, revision=revision),
                s,
            )

        old = read()
        self.assertEqual(old["home"], "watch-demo")
        self.assertNotIn("ha/ac-01", json.dumps(old))
        edit(0, "seek", day=1, offset=50)
        edit(1, "replace")
        changed = read()
        self.assertEqual(changed["changes"][-1]["kind"], "replacement")
        self.assertEqual(changed["version"], 2)
        self.assertEqual(changed["revision"], 2)
        bedroom = self.call("/api/graph", sid=s)
        self.assertEqual(bedroom["home"], "lab")
        self.assertNotIn("ha/bath-unit", json.dumps(bedroom))
        self.assertFalse(bedroom["changes"])
        edit(2, "seek", day=0, offset=0)
        self.assertEqual(old | {"revision": 3}, read())

    def test_two_room_console_cannot_send_actions_or_extract_other_evidence(self):
        sid = self.call("/api/new", 201, {})["session"]
        prior = self.call("/api/record", sid=sid)
        self.call("/api/rooms", 410)
        menu = self.call("/api/rooms", sid=sid)
        self.assertNotIn("files", menu)
        base = "/api/rooms/play/1/main/typical/entity_gate/meter/full"
        expected = self.call(base, sid=sid)
        self.assertIsNone(expected["rows"][0])
        self.assertNotIn("observed", expected)
        for name in (
            "observed",
            "outcomes",
            "model-mean",
            "manifest.json",
            "/data",
            "masks/fit",
            "results/valid_new/main",
        ):
            self.call("/api/rooms/" + name, 400, sid=sid)
        for path in (base, base.replace("/play/", "/check/"), "/api/rooms/results/test_new/main"):
            self.call(path, 410)
            self.call(path, 404, dict(action="send"), sid)
        self.call(
            base.replace("typical", "on2h").replace("play/1", "check/1").replace("full", "cold"),
            400,
            sid=sid,
        )
        self.call(base.replace("typical", "unverified"), 400, sid=sid)
        self.assertEqual(prior, self.call("/api/record", sid=sid))
        self.call(
            "/api/action",
            200,
            dict(screen="study", revision=prior["revision"], action="wipe", payload={}),
            sid,
        )
        self.call(base, 410, sid=sid)

    def test_timing_demo_cannot_change_state_or_read_other_replies(self):
        body = dict(arm="trees", peer="first", item=1, hour=95, blocks=["open"] * 3, stop=None)
        self.call("/api/asking", 410)
        self.call("/api/asking/play", 410, body)
        sid = self.call("/api/new", 201, {})["session"]
        record = self.call("/api/record", sid=sid)
        self.call("/api/asking/play", 404, sid=sid)
        self.call("/api/asking", 404, {}, sid)
        data = self.call("/api/asking", sid=sid)
        self.assertEqual(data["examples"], 10)
        self.assertTrue({"model", "cases", "delivery", "lag", "reply"}.isdisjoint(data))
        a = self.call("/api/asking/play", 200, body, sid)
        self.assertIsNone(a["paths"][0]["question"]["response"])
        self.assertEqual(len(a["paths"][0]["openings"]), 2)
        for update in [
            dict(arm="send"),
            dict(item=0),
            dict(item=True),
            dict(stop=False),
            dict(hour=265),
            dict(hour=1.5),
            dict(blocks=["open"]),
            dict(blocks=["fake"] * 3),
            dict(action="start"),
            dict(acknowledge=True),
            dict(peer=[]),
        ]:
            with self.subTest(update=update):
                self.call("/api/asking/play", 400, body | update, sid)
        self.assertEqual(self.call("/api/record", sid=sid), record)

    def test_order_exercise_no_commands_no_grading_data_leakage(self):
        prefix = "/api/lab/order/"
        self.call(prefix + "B001/0", 410)
        sid = self.call("/api/new", 201, {})["session"]
        before = self.call("/api/record", sid=sid)
        info = self.call("/api/lab", sid=sid)["order"]
        self.assertTrue(info["available"])
        self.assertEqual(info["trials"], 120)
        for key in ("cases", "commands", "seed"):
            self.assertNotIn(key, info)
        for path in ("B000/0", "B001/-1", "B003/4", "B121/1", "motion-echo-0/0", "meter-fresh-6/0"):
            self.call(prefix + path, 400, sid=sid)
        self.call(prefix + "B002/2", 404, {}, sid)
        current = self.call(prefix + "motion-same-1/0", sid=sid)
        task = current["task"]
        self.assertNotIn("key", current)
        prior = self.call(prefix + task + "/1", sid=sid)
        self.assertEqual(current["readings"], prior["readings"])
        self.assertNotIn("commands", prior)
        self.assertNotIn("profile", prior)
        after = self.call(prefix + task + "/2", sid=sid)
        self.assertEqual(after["first"]["result"], "sample_conflict")
        self.assertNotIn("follow", after)
        self.assertEqual(
            self.call(prefix + "unit-restored-5/3", sid=sid)["follow"]["result"], "duplicate"
        )
        self.assertEqual(self.call("/api/record", sid=sid), before)

    def test_ha_fields_stream_and_owner_checks_are_not_interchangeable(self):
        root = "/api/lab/types/"
        self.call(root + "fields/0", 410)
        sid = self.call("/api/new", 201, {})["session"]
        before = self.call("/api/record", sid=sid)
        for bad in ("fields/1", "stream/-1", "checks/2", "stream/5", "edit/0", "stream/1/1"):
            self.call(root + bad, 400, sid=sid)
        self.call(root + "checks/0", 404, {}, sid)
        fields = self.call(root + "fields/0", sid=sid)
        self.assertEqual(fields["role"], "system-read-only")
        self.assertEqual(len(fields["inventory"]), 25)
        self.assertNotIn("stream", fields)
        self.assertNotIn("checks", fields)
        last = self.call(root + "stream/4", sid=sid)
        for i in range(5):
            part = self.call(root + "stream/" + str(i), sid=sid)
            self.assertEqual(part["stream"], last["stream"][: i + 1])
            self.assertNotIn("command", json.dumps(part))
            self.assertNotIn("checks", part)
            self.assertNotIn("inventory", part)
        checks = self.call(root + "checks/0", sid=sid)
        self.assertEqual(checks["role"], "test_owner")
        self.assertEqual(len(checks["checks"]), 15)
        self.assertNotIn("stream", checks)
        self.assertNotIn("inventory", checks)
        self.assertEqual(self.call("/api/record", sid=sid), before)

    def test_feedback_endpoints_only_expose_the_chosen_time(self):
        root = "/api/lab/feedback/"
        self.call(root + "valid/0", 410)
        sid = self.call("/api/new", 201, {})["session"]
        before = self.call("/api/record", sid=sid)
        meta = self.call("/api/lab", sid=sid)["feedback"]
        self.assertTrue(meta["available"])
        self.assertEqual(len(meta["choices"]), 28)
        for bad in (
            "compare/1",
            "B000/0",
            "late_unit/6",
            "valid/-1",
            "valid/0/1",
            "cancel/act",
            "ir/0",
        ):
            self.call(root + bad, 400, sid=sid)
        self.call(root + "valid/1", 404, {}, sid)
        previous = self.call(root + "late_temp/3", sid=sid)
        self.assertNotIn("result", previous)
        self.assertFalse(previous["notices"])
        self.assertIsNone(previous["events"][-1]["status"]["reached"])
        end = self.call(root + "late_temp/5", sid=sid)
        self.assertEqual(end["result"], "room_unknown")
        self.assertEqual(len(end["notices"]), 1)
        self.assertEqual(len(self.call(root + "compare/0", sid=sid)["rows"]), 15)
        self.assertEqual(previous, self.call(root + "B002/3", sid=sid))
        self.assertEqual(self.call("/api/record", sid=sid), before)

    def test_bath_stream_never_runs_a_task(self):
        prefix = "/api/lab/signals/"
        self.call(prefix + "room/0", 410)
        sid = self.call("/api/new", 201, {})["session"]
        before = self.call("/api/record", sid=sid)
        bio = self.call("/api/lab", sid=sid)["signals"]
        self.assertEqual(bio["steps"], 57)
        self.assertNotIn("events", bio)
        for path in ("controls/0", "bench/-1", "room/57", "room/0/extra", "room/false", "withdrawal/5"):
            self.call(prefix + path, 400, sid=sid)
        self.call(prefix + "bench/47", 404, {}, sid)
        room = self.call(prefix + "room/48", sid=sid)
        bench = self.call(prefix + "bench/48", sid=sid)
        self.assertNotIn("command", json.dumps(room))
        self.assertEqual(bench["events"], room["events"])
        self.assertEqual(bench["rows"][-1]["proof"]["command"]["setpoint"], 26)
        withdrawal = self.call(prefix + "withdrawal/0", sid=sid)
        self.assertEqual(withdrawal["counts"]["remaining"], 0)
        self.assertEqual(self.call("/api/record", sid=sid), before)

    def test_room_changes_are_a_separate_read_only_experiment(self):
        self.call("/api/lab/moves", 410)
        sid = self.call("/api/new", 201, {})["session"]
        self.call("/api/lab/moves", 404, {}, sid)
        lab = self.call("/api/lab", sid=sid)
        self.assertNotIn("moves", lab["cyd"])
        report = self.call("/api/lab/moves", sid=sid)
        self.assertEqual(len(report["moves"]), 60)
        self.assertFalse(report["physical"])
        self.assertEqual(report["commands"], 0)
        self.assertEqual(self.call("/api/record", sid=sid)["revision"], 0)

    def test_gateway_evidence_cannot_cross_view_or_run_commands(self):
        sid = self.call("/api/new", 201, {})["session"]
        self.call("/api/lab/cyd/ha/0", 410)
        self.call("/api/lab/cyd/bench/0", 410)
        lab = self.call("/api/lab", sid=sid)
        self.assertEqual(lab["cyd"]["steps"], 22)
        for path in ("act/1", "bench/-1", "ha/22", "ha/1.0", "bench/1/extra"):
            self.call("/api/lab/cyd/" + path, 400, sid=sid)
        self.call("/api/lab/cyd/ha/1", 404, {}, sid)
        a = self.call("/api/lab/cyd/ha/9", sid=sid)
        b = self.call("/api/lab/cyd/bench/9", sid=sid)
        self.assertNotIn("trace", a)
        self.assertEqual(a["services"], b["services"])
        self.assertEqual(a["services"][-1]["outcome"], "unknown")
        self.assertEqual(a["readings"], b["readings"])
        self.assertEqual(a["readings"][-1]["label"], "timeout")
        self.assertEqual(b["trace"][-1]["kind"], "read")
        self.assertFalse(any(e["kind"] == "ack" and e["release"] for e in b["trace"]))
        self.assertEqual(self.call("/api/record", sid=sid)["revision"], 0)

    def test_isolated_lab_only_exports_evidence(self):
        sid = self.call("/api/new", 201, {})["session"]
        self.call("/api/lab", 410)
        self.call("/api/lab/air/dry/0", 410)
        self.call("/api/lab/bed/auto/0", 410)
        self.call("/api/lab/bed/auto/-1", 400, sid=sid)
        self.call("/api/lab/bed/notacase/1", 400, sid=sid)
        bedroom = self.call("/api/lab/bed/auto/0", sid=sid)
        self.assertFalse(bedroom["events"])
        self.assertNotIn("result", bedroom)
        page = self.call("/api/lab", sid=sid)
        self.assertEqual(page["collector"]["collector_writes"], 0)
        data = self.call("/api/lab/air/delay/0", sid=sid)
        self.assertEqual(len(data["rows"]), 1)
        self.assertEqual(data["commands"], [])
        for path in ("dry/-1", "dry/999", "unknown/1", "missing/0/1"):
            self.call("/api/lab/air/" + path, 400, sid=sid)
        self.call("/api/action", 400, dict(screen="lab", action="start", revision=0, payload={}), sid)
        self.assertEqual(self.call("/api/bedroom", sid=sid)["revision"], 0)
        self.assertIsNone(self.call("/api/bedroom", sid=sid)["task"])

    def test_invalid_requests(self):
        sid = self.call("/api/new", 201, {})["session"]
        body = dict(screen="bedroom", action="configure", revision=0, payload={})
        for update in (
            dict(screen=[]),
            dict(action="trigger_ha"),
            dict(payload=None),
            dict(payload=dict(temperature=float("nan"))),
            dict(payload=dict(master=1)),
            dict(payload=dict(long="1" * 8193)),
        ):
            self.call("/api/action", 400, body | update, sid)
