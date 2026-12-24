"""A synthetic demonstration may reveal only the chosen and already visible reply."""

from __future__ import annotations

import unittest

from omni.ask_archive import play


def frame(t, item=1, arm="trees", peer="first", blocks=None, stop=None):
    return play(dict(item=item, arm=arm, peer=peer, hour=t, blocks=blocks or ["open"] * 3, stop=stop))


class TimingDemo(unittest.TestCase):
    def test_applied_conditions_end_at_the_cursor(self):
        observed = ["open", "unknown", "binding"]
        for now, count in ((0, 1), (71, 1), (72, 2), (143, 2), (144, 3), (264, 3)):
            with self.subTest(now=now):
                state = frame(now, blocks=observed, stop=96)
                self.assertEqual(state["applied"]["blocks"], observed[:count])
                self.assertEqual(state["applied"]["stop"], 96 if now >= 96 else None)
                if now < 144:
                    self.assertEqual(state, frame(now, blocks=observed[:2] + ["open"], stop=96))
        self.assertEqual(frame(0, stop=0)["applied"]["stop"], 0)
        self.assertNotEqual(frame(96)["applied"], frame(96, blocks=observed)["applied"])

    def test_unknown_member_hides_until_a_new_verified_contact(self):
        mask = ["open", "unknown", "no_app"]
        for t in (72, 73, 144, 180):
            r = frame(t, blocks=mask)
            self.assertIsNone(r["member"])
            for path in r["paths"]:
                self.assertTrue(path["hidden"])
                self.assertIsNone(path["question"])
                self.assertIsNone(path["memory"])
                for opening in path["openings"]:
                    self.assertIsNone(opening["values"])
                    self.assertNotIn("confirmed", opening["choice"])
        self.assertIsNotNone(frame(144, blocks=["open", "unknown", "open"])["member"])
        self.assertIsNotNone(frame(264, blocks=mask)["member"])

    def test_shadow_reply_and_return_to_earlier_time(self):
        t0 = frame(0)
        a, b = t0["paths"]
        self.assertFalse(a["openings"][0]["choice"]["take"])
        self.assertTrue(b["openings"][0]["choice"]["take"])
        for path in (a, b):
            self.assertFalse(path["used"])
            self.assertIsNone(path["question"])
            self.assertEqual(len(path["openings"]), 1)
        self.assertTrue(frame(72)["paths"][0]["openings"][1]["choice"]["take"])
        before = frame(95)["paths"][0]
        self.assertEqual(
            before["question"], dict(at=72, delivery="read", response=None, confirmed72=None)
        )
        self.assertIsNone(before["memory"])
        after = frame(96)["paths"][0]
        self.assertEqual(after["memory"]["value"], "remind10")
        self.assertIsNone(after["question"]["confirmed72"])
        self.assertTrue(frame(144)["paths"][0]["question"]["confirmed72"])
        self.assertIsNone(frame(263)["paths"][0]["follow"])
        final = frame(264)["paths"]
        self.assertEqual(final[0]["follow"]["advice"], "suggest")
        self.assertEqual(final[1]["follow"]["advice"], "quiet")
        self.assertIsNone(final[1]["question"]["response"])
        self.assertEqual(frame(95)["paths"][0], before)
        self.assertEqual(frame(0), t0)

    def test_only_once_and_distinct_participant_replies(self):
        from omni.ask_runtime import ARMS

        for item in range(1, 11):
            for arm in ARMS:
                paths = frame(217, item=item, arm=arm, peer=arm)["paths"]
                self.assertEqual(paths[0], paths[1])
                r = paths[0]
                if not r["blocked"]:
                    self.assertEqual(
                        sum(e["choice"]["take"] for e in r["openings"]), int(arm != "observe")
                    )
                self.assertEqual(r["used"], arm != "observe")
        self.assertEqual(frame(1, 2)["paths"][1]["memory"]["value"], "off")
        self.assertEqual(frame(1, 3)["paths"][0]["memory"]["value"], "quiet")
        self.assertEqual(frame(1, 2)["paths"][1]["memory"]["value"], "off")

    def test_revoke_at_response_and_rebind_before_future_slots(self):
        for t in (1, 73, 96, 97, 264):
            r = frame(264, stop=t)["paths"][0]
            self.assertIsNone(r["memory"])
            self.assertEqual(r["follow"]["advice"], "quiet")
            self.assertEqual(r["blocked"], "revoked")
            self.assertEqual(r["used"], t > 72)
            if t > 72:
                self.assertEqual(r["question"]["response"] is not None, t > 96)
        self.assertEqual(frame(95, stop=96), frame(95))
        self.assertEqual(frame(96)["paths"][0]["memory"]["value"], "remind10")
        self.assertIsNone(frame(264, 7)["paths"][0]["memory"])
        self.assertEqual(frame(264, 7)["paths"][0]["blocked"], "revoked")
        self.assertEqual(frame(264, 9)["paths"][0]["blocked"], "binding")
        self.assertTrue(frame(264, 9)["paths"][0]["question"]["confirmed72"])
        self.assertFalse(frame(264, blocks=["binding", "open", "open"])["paths"][0]["used"])

    def test_exception_wrong_member_late_and_delivery_gap(self):
        for item, status in [(4, "exception"), (5, "other_member")]:
            r = frame(96, item)["paths"][0]
            self.assertIsNone(r["memory"])
            self.assertEqual(r["question"]["response"]["status"], status)
        late = frame(144, 6)["paths"][0]["question"]
        self.assertFalse(late["confirmed72"])
        self.assertIsNone(late["response"])
        self.assertEqual(frame(168, 6)["paths"][0]["memory"]["value"], "remind10")
        self.assertFalse(frame(168, 6)["paths"][0]["question"]["confirmed72"])
        failed = frame(264, 8)["paths"][0]
        self.assertTrue(failed["used"])
        self.assertEqual(failed["question"]["delivery"], "failed")
        self.assertIsNone(failed["question"]["response"])

    def test_future_blocks_and_unchosen_outcomes_cannot_alter_the_prefix(self):
        from copy import deepcopy

        from omni.ask_archive import archive, simulate

        self.assertEqual(frame(71), frame(71, blocks=["open", "revoked", "unknown"], stop=101))
        data = archive("examples")
        case = deepcopy(data["cases"][0])
        for j in [0, 2]:
            case["reply"][j] = 4
            case["lag"][j] = 1
        case["survey"] = [1, 1, 1, 1]
        case["reply"][1] = 1

        def run(t):
            return simulate(data["model"], case, 1, "trees", t, ["open"] * 3, None)

        self.assertEqual(run(95), frame(95)["paths"][0])
        self.assertEqual(run(96)["memory"]["value"], "off")
        self.assertEqual(frame(96)["paths"][0]["memory"]["value"], "remind10")
        case["lag"][1] = 220
        before = run(264)
        case["lag"][1] = -1
        self.assertEqual(run(264), before)
