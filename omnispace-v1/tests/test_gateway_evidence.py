import json
import unittest
from pathlib import Path

from tools.verify_gateway import verify

DATA = Path(__file__).resolve().parents[1] / "data/cyd-core.json"


class NativeGatewayEvidence(unittest.TestCase):
    def test_complete_loopback_run(self):
        summary = verify(DATA.read_bytes())
        self.assertEqual(summary["steps"], 22)
        self.assertEqual(summary["commands"], 5)
        self.assertEqual(summary["blocked"], 4)
        self.assertEqual(summary["unknown"], 3)
        self.assertEqual(summary["ir"], 2)
        self.assertEqual(summary["leds"], 2)
        self.assertEqual(summary["after_restart"], 0)
        self.assertGreaterEqual(summary["timeout"], 5)
        self.assertGreaterEqual(summary["silent"], 30)

    def test_reject_distorted_or_excess_evidence(self):
        for mutation in (
            "early",
            "surplus",
            "real",
            "session",
            "no_wait",
            "overclaim",
            "receipt",
            "replayed",
            "unscoped",
            "stale",
            "retained",
            "raw",
            "faked_watch",
            "sensor",
            "wrong_move",
            "lost_release",
            "foreign_boot",
            "bad_revision",
            "released_before_check",
        ):
            with self.subTest(mutation=mutation):
                r = json.loads(DATA.read_bytes())
                events = r["events"]
                groups = {k: [e for e in events if e["kind"] == k] for k in {x["kind"] for x in events}}
                checks = {e["label"]: e for e in groups["read"]}
                if mutation == "early":
                    groups["service"][4]["elapsed"] = 4.995
                elif mutation == "surplus":
                    r["sources"]["ssid"] = "unused"
                elif mutation == "real":
                    r["physical"] = True
                elif mutation == "session":
                    groups["cmd"][4]["session"] = groups["cmd"][0]["session"]
                elif mutation == "no_wait":
                    checks["waiting"]["states"]["ready"] = "on"
                elif mutation == "overclaim":
                    checks["late"]["states"]["result"] = "transmitted_only"
                elif mutation == "receipt":
                    next(x for x in groups["ack"] if x["release"])["ir"] += 1
                elif mutation == "replayed":
                    events.append(groups["cmd"][-1] | {"boot": 2, "t": events[-1]["t"] + 1})
                elif mutation == "unscoped":
                    r["observations"] = "owner"
                elif mutation == "stale":
                    checks["stale"]["states"]["led"] = "blue"
                elif mutation == "retained":
                    next(x for x in groups["hello"] if x["retained"])["retained"] = False
                elif mutation == "raw":
                    events[1]["parameters"] = []
                elif mutation == "faked_watch":
                    groups["observed"][0]["uptime_ms"] += 1
                elif mutation == "sensor":
                    checks["ready"]["states"]["signal"] = "on"
                elif mutation == "wrong_move":
                    next(e for e in groups["config"] if e["room"] == "书房")["room"] = "主卧"
                elif mutation == "lost_release":
                    events.remove([x for x in groups["config_ack"] if x["release"]][1])
                elif mutation == "foreign_boot":
                    next(e for e in groups["config"] if e["room"] == "书房")["boot"] = 2
                elif mutation == "bad_revision":
                    next(e for e in groups["config"] if e["room"] == "书房")["revision"] += 1
                elif mutation == "released_before_check":
                    moved = [x for x in groups["config_ack"] if x["release"]][1]
                    events.remove(moved)
                    moved["t"] = checks["reconfiguring"]["t"]
                    events.insert(events.index(checks["reconfiguring"]), moved)
                with self.assertRaises((AssertionError, ValueError)):
                    verify(json.dumps(r).encode())
