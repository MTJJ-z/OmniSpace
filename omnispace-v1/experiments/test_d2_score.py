"""Policy choice must ignore all held-out outcomes and all oracle information."""

import unittest
from copy import deepcopy

import numpy as np

from experiments.d2 import models, oracle, score
from experiments.d2 import population as p
from omni.d2_policy import ARMS


class Scoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parts = []
        for seed in p.PILOT:
            d = p.Design(seed, True)
            context, a, _ = p.generate(d, "train")
            cal, b, _ = p.generate(d, "cal")
            panel, row, paths = p.generate(d, "test_null")
            prediction = models.train(context, a, cal, b, seed)
            result = models.replay(panel, prediction)
            parts.append((seed, panel, result, row, paths))
        cls.parts = parts
        cls.visible = score.evaluate([x[:-1] for x in parts])

    def test_no_effect_oracle_and_eligible_cost(self):
        review = oracle.inspect(self.parts, self.visible)
        for k in ARMS:
            arm = review["arms"][k]
            self.assertEqual(arm["truth"]["mean"], 0)
            self.assertEqual(arm["survey_reduction"], 0)
            self.assertEqual(arm["benefit"]["on_schedule"], 0)
            self.assertEqual(arm["planned"], 448)
            self.assertEqual(arm["unchanged"], 448)
            self.assertEqual(arm["latent"]["delivered"] + arm["latent"]["blocked_after_choice"], 448)
            self.assertAlmostEqual(
                arm["error"]["effect"], self.visible["arms"][k]["estimates"]["effect"]["mean"]
            )

    def test_assignment_diagnostics_and_other_labels_are_separate(self):
        self.assertNotIn("oracle", self.visible)
        self.assertTrue(all(x != "supported" for x in self.visible["refusals"].values()))
        for k, row in self.visible["arms"].items():
            end = row["ratings"][-1]
            self.assertEqual(row["reached"], end["rated"] + end["unknown"])
            self.assertEqual(row["assigned"], row["reached"] + row["failed"] + row["not_sent"])
            self.assertEqual(sum(row["slot"]), row["planned"])
            if k == "agent":
                self.assertEqual(row["vs_agent"]["effect"]["mean"], 0)
        self.assertEqual(self.visible["episodes"], 1792)
        with self.assertRaises(ValueError):
            score.select({"test_new": self.visible, "dev_time": self.visible})

    def test_no_override_of_infeasible_context(self):
        _, panel, result, _, _ = deepcopy(self.parts[0])
        result.selected[0, 0] = -1
        with self.assertRaises(ValueError):
            score.validate(panel, result)
        result.selected[0, 0] = 0
        panel.gate[0, 0] = 1
        with self.assertRaises(ValueError):
            score.validate(panel, result)
        for v in (result.q0, result.q1, result.appraisal):
            v[0, 0] = np.nan
        with self.assertRaises(ValueError):
            score.validate(panel, result)

    def test_prespecified_budget_and_downside_rule(self):
        scores = {k: deepcopy(self.visible) for k in p.DEV}
        for group in scores.values():
            for arm in group["arms"].values():
                arm["estimates"]["effect"].update(mean=10.0, household_95=[2.0, 18.0])
                for diff in arm["vs_agent"].values():
                    diff["mean"] = 0
        self.assertEqual(score.select(scores)["winner"], "agent")
        row = scores["dev_new"]["arms"]["linear"]
        row["estimates"]["effect"]["mean"] += 0.5
        self.assertEqual(score.select(scores)["winner"], "agent")
        row["estimates"]["effect"]["mean"] += 0.01
        self.assertEqual(score.select(scores)["winner"], "linear")
        row["vs_agent"]["ceiling"]["mean"] = 0.02
        self.assertEqual(score.select(scores)["winner"], "agent")
        row["vs_agent"]["ceiling"]["mean"] = 0.0
        row["vs_agent"]["complaints"]["mean"] = 0.012
        self.assertEqual(score.select(scores)["winner"], "agent")
        for arm in scores["dev_time"]["arms"].values():
            arm["estimates"]["effect"]["household_95"][0] = 0.0
        self.assertEqual(score.select(scores)["winner"], "quiet")
