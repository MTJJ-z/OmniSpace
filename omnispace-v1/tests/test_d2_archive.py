"""The teaching deck is behind projections, not part of the static client assets."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from omni import d2
from omni import d2_archive as demo
from omni.d2_policy import ARMS
from omni.web import asset


def frame(**changes):
    data = dict(
        item=1, arm="linear", peer="agent", prior=[], minute=-1, choice=None, gate="open", compare=False
    )
    return demo.play(data | changes)


class Playback(unittest.TestCase):
    def test_prior_choices_only_return_to_the_visible_exercise(self):
        prior = ["paused", "quiet"]
        pending = frame(prior=prior)
        self.assertEqual(pending["prior"], prior)
        self.assertIsNot(pending["prior"], prior)
        self.assertNotEqual(frame(prior=["quiet", "quiet"])["prior"], pending["prior"])
        self.assertNotIn("prior", frame(prior=prior, minute=-5))
        for gate in ("known_member", "trial_consent", "same_binding"):
            self.assertNotIn("prior", frame(prior=prior, gate=gate))

    def test_agreement_is_not_an_observed_control_group(self):
        opening = frame(minute=-5)
        self.assertEqual(
            set(opening), {"item", "slot", "minute", "selected", "commands", "sent", "simulated"}
        )
        pre = frame()
        self.assertIn("signals", pre)
        self.assertNotIn("record", pre)
        self.assertNotIn("pair", pre)
        for v in ("quiet", "remind"):
            end = frame(choice=v, minute=demo.END)
            self.assertEqual(end["record"]["matched"], v == "remind")
            self.assertNotIn("pair", end)
            both = frame(choice=v, minute=demo.END, compare=True)
            self.assertEqual(both["pair"]["reduction"], 73)
            self.assertTrue(all("rating" not in t for t in (both["pair"], both["record"])))
            self.assertIsNone(both["record"]["feedback"])
            self.assertEqual(both["record"]["observed"], both["pair"]["remind"])
        self.assertEqual(frame(), pre)

    def test_visible_clock_and_unknown_after_horizon(self):
        for minute, n, elapsed in [
            (0, 1, 0),
            (8, 1, 8),
            (9, 2, 9),
            (25, 2, 9),
            (26, 3, 9),
            (50, 3, 33),
            (51, 4, 34),
            (120, 4, 34),
            (4319, 4, 34),
            (4320, 4, 34),
        ]:
            row = frame(item=4, choice="quiet", minute=minute)["record"]
            events = row["observed"]["events"]
            self.assertEqual(len(events), n)
            self.assertTrue(all(v["minute"] <= minute for v in events))
            self.assertEqual(row["observed"]["elapsed"], elapsed)
            self.assertEqual(row["observed"]["current"] is None, minute >= 120)
            self.assertEqual(row["feedback"], dict(hour=72, rating=1) if minute == 4320 else None)
            self.assertEqual(row["branch"], "answered" if minute == 4320 else "unanswered")

    def test_altered_room_invalidates_this_episode_and_keeps_budget(self):
        for reason in d2.REASONS[1:]:
            shown = frame(gate=reason)
            self.assertFalse({"advice", "signals", "record", "pair", "summary"} & set(shown))
            with self.assertRaises(ValueError):
                frame(gate=reason, choice="remind", minute=0)
            after = frame(
                prior=[reason, "quiet", "quiet"], minute=demo.END, choice="remind", compare=True
            )
            self.assertEqual(after["selected"], 3)
            self.assertEqual(after["summary"]["rows"][0], dict(slot=0, gate=reason))
            self.assertEqual(after["summary"]["choices"][0]["selected"], 3)
        for reason in ("same_binding", "trial_consent", "known_member"):
            hidden = frame(
                gate=reason,
                prior=["quiet", "remind", "quiet"],
                minute=demo.END,
                choice="quiet",
                compare=True,
            )
            self.assertIsNone(hidden["selected"])
            self.assertNotIn("summary", hidden)

    def test_one_of_four_without_future_predictions(self):
        for name in ARMS:
            selected = None
            for slot in range(4):
                current = frame(item=10, prior=["quiet"] * slot, arm=name)
                a = current["advice"][0]
                if a["pick"]:
                    self.assertIsNone(selected)
                    selected = slot
                self.assertEqual(a["selected"], selected)
            self.assertIsNotNone(selected)
            all_four = frame(
                item=10,
                prior=["quiet", "quiet", "remind"],
                arm=name,
                minute=demo.END,
                choice="quiet",
                compare=True,
            )
            choices = all_four["summary"]["choices"]
            self.assertEqual(choices[1]["selected"], selected)
            self.assertEqual(choices[0]["selected"], 2)
            for c in choices:
                self.assertEqual(
                    c["reduction"], all_four["summary"]["rows"][c["selected"]]["reduction"]
                )

    def test_closed_schema_and_no_hidden_asset(self):
        for key in (
            "data/d2/cases.json.gz",
            "/assets/../data/d2/manifest.json",
            "/data/d2/manifest.json",
        ):
            self.assertIsNone(asset(key))
        for path in (["test_new", "cases"], ["cases"], ["model-12539"], ["test_unknown"]):
            with self.assertRaises(ValueError):
                demo.route(path)
        for payload in [
            dict(item=True),
            dict(minute=0),
            dict(item=161),
            dict(minute=2.5),
            dict(prior=["remind", "remind"]),
            dict(prior=["quiet"] * 4),
            dict(prior=["open"]),
            dict(prior=["remind"], choice="remind", minute=0),
            dict(compare=True, choice="quiet", minute=4319),
            dict(gate="occupied", choice="quiet", minute=15),
            dict(commands=[]),
            dict(arm={}),
            dict(peer=0),
        ]:
            with self.assertRaises(ValueError):
                frame(**payload)
        self.assertEqual(demo.route([])["selection"]["winner"], "linear")
        output = demo.route(["test_new"])
        output["observed"]["homes"] = -1
        self.assertEqual(demo.route(["test_new"])["observed"]["homes"], 6400)
        shown = frame()
        shown["signals"]["weak_link"] = 20
        self.assertNotEqual(frame()["signals"]["weak_link"], 20)

    def test_partial_failure_independent_of_history(self):
        original = demo._archive

        def archive(name):
            if name.startswith("model-"):
                raise ValueError("损坏")
            return original(name)

        with patch.object(demo, "_archive", archive):
            answer = frame(choice="quiet", minute=20)
            self.assertTrue(answer["record"]["observed"])
            self.assertEqual(answer["advice"][0]["reason"], "no_model")
            self.assertNotEqual(answer["advice"][1]["reason"], "no_model")
            last = frame(
                choice="quiet",
                minute=demo.END,
                prior=["remind", "quiet", "quiet"],
                gate="paused",
                compare=True,
            )
            self.assertIsNone(last["summary"]["choices"][1]["reduction"])
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "manifest.json").write_text("{}")
            with patch.object(demo, "ROOT", Path(tmp)):
                demo._archive.cache_clear()
                with self.assertRaisesRegex(ValueError, "校验"):
                    frame()
        demo._archive.cache_clear()
