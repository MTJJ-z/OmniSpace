"""Portable timing only. Neither a budget spend nor a reminder can be emitted here."""

import unittest

from omni.ask_runtime import ARMS, CONTEXT, GATES, consider, estimate


class AskRuntime(unittest.TestCase):
    def setUp(self):
        self.values = [2, 1, 1, 0, 1, 3, 1, 1, 0, 0, 0, 0, 0]

    def test_gates_and_exhaustion_precede_even_the_last_chance(self):
        for arm in ARMS:
            for i, gate in enumerate(GATES[1:], 1):
                self.assertEqual(consider(None, arm, 2, None, i, 2), dict(take=False, why=gate))
            self.assertEqual(
                consider(None, arm, 2, None, 0, 2, used=True), dict(take=False, why="used")
            )

    def test_missing_model_and_bad_input_abstain(self):
        self.assertEqual(
            consider(None, "linear", 0, self.values, 0, 0), dict(take=False, why="unavailable")
        )
        for bad in (self.values[:-1], self.values[:-1] + [1], [float("nan")] + self.values[1:]):
            with self.assertRaises(ValueError):
                consider({}, "linear", 0, bad, 0, 0)
        for gate in (-1, True, len(GATES)):
            with self.assertRaises(ValueError):
                consider({}, "middle", 0, self.values, gate, 0)

    def test_exact_boundary_and_risk(self):
        spec = dict(
            features=list(CONTEXT),
            heads={
                "linear": {"confirmed": {"head": {"rate": 0.4}}, "disrupted": {"head": {"rate": 0.3}}}
            },
            prices={k: [dict(bias=0.4, lower=0)] for k in ("linear", "considerate")},
        )
        decision = consider(spec, "linear", 0, self.values, 0, 2)
        self.assertTrue(decision["take"])
        self.assertEqual(decision["threshold"], 0.4)
        self.assertFalse(consider(spec, "considerate", 0, self.values, 0, 2)["take"])
        self.assertTrue(consider(spec, "considerate", 2, self.values[:-1] + [2], 0, 2)["take"])

    def test_non_finite_probability_stops_before_deciding(self):
        for number in (float("nan"), 1.3, -0.01):
            with self.assertRaises(ValueError):
                estimate({"head": {"rate": number}}, self.values)
