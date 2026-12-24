"""Serving side invariants without the training stack."""

from __future__ import annotations

import math
import unittest

from omni import room_channels as c
from omni import room_graph as g
from omni import room_runtime as rt


def rows():
    return [[(None, None, c.MISSING)] * c.FRAMES for _ in c.ROLES]


def baseline():
    return dict(name="persist", schema=c.SCHEMA, rate=[0.25] * 5, scale=[[1.0, 0.0]] * 5)


class Inputs(unittest.TestCase):
    def test_mask_including_all_flags_before_history(self):
        data = rows()
        typed = rt.Context.encode(2, data, typical=True)
        independent = rt.Context.encode(2, data, typical=False)
        for j in c.MASKED:
            self.assertFalse(any(typed.x[j]))
            self.assertEqual(sum(independent.x[j]), c.FRAMES)
            data[j] = None
        self.assertEqual(rt.Context.encode(2, data, typical=True), typed)
        data[g.slot(0, "water")][-1] = (1, 120, c.OK)
        self.assertNotEqual(rt.Context.encode(2, data, typical=True), typed)

    def test_no_fill_for_unknown_temperature_or_meter(self):
        for invalid in (
            ("humidity", 103, 1, 0),
            ("temperature", math.nan, 1, c.OK),
            ("power", -1, 2, c.OK),
            ("heating", 0.99, 1, c.OK),
            ("water", None, 0, c.STALE),
            ("power", 1, 2, c.OFFLINE),
            ("vent", None, None, False),
            ("vent", True, 1, c.OK),
            ("vent", 0, True, c.OK),
            ("power", 33, 121, c.OK),
            ("late", 24, 0, c.OK),
            ("late", 22, -1, c.OK),
        ):
            with self.subTest(raw=invalid), self.assertRaises(ValueError):
                rt.sample(*invalid)
        valid = rt.sample("heating", 0, 120, c.OK)
        self.assertEqual(valid[:3], (-1.0, 1.0, 1.0))
        self.assertEqual(rt.sample("heating", None, None, c.OFFLINE)[0:3], (0.0, 0.0, 0.0))

    def test_only_selected_heads_probabilities(self):
        data = rows()
        for value in (None, 0, 1):
            if value is not None:
                data[0][-1] = (value, 2, c.OK)
            actual, trace = rt.infer(baseline(), rt.Context.encode(0, data, typical=False))
            self.assertIsNone(trace)
            self.assertEqual(actual, dict.fromkeys(c.TASKS[1:], 0.25 if value is None else value))
            typical, _ = rt.infer(baseline(), rt.Context.encode(0, data, typical=True))
            self.assertEqual(typical, {"typical": 0.25})

    def test_layout_and_shape_refused(self):
        for invalid in (True, 1.0, 16, -1):
            with self.assertRaises(ValueError):
                rt.Context.encode(invalid, rows(), typical=True)
        data = rows()
        data[1].pop()
        with self.assertRaises(ValueError):
            rt.Context.encode(0, data, typical=True)
        with self.assertRaises(ValueError):
            rt.Context.encode(0, rows()[:-1], typical=True)
        x = rt.Context.encode(0, rows(), typical=True)
        with self.assertRaises(ValueError):
            rt.infer(baseline(), x, "meter")
        with self.assertRaises(ValueError):
            rt.infer(baseline() | dict(schema="wrong"), x)
        with self.assertRaises(ValueError):
            rt.infer(baseline() | dict(rate=[float("nan")] * 5), x)


class Graphs(unittest.TestCase):
    def test_renormalization_and_no_self_transfer(self):
        for unit in ("object", "entity"):
            for layout in range(c.LAYOUTS):
                for cut in (*g.SINGLES, "all"):
                    graph = g.graph(layout, unit, cut)
                    for j, row in enumerate(rt.prior(graph, {})):
                        weights = rt.scale_row(row)
                        self.assertEqual(weights[j], 0)
                        self.assertAlmostEqual(sum(weights), float(cut != "all"))
                        if cut != "all":
                            a, b = g.SINGLES[cut]
                            if b in graph.members[j]:
                                self.assertEqual(
                                    weights[next(i for i, x in enumerate(graph.members) if a in x)], 0
                                )
        self.assertAlmostEqual(sum(rt.scale_row([None, -900, 900])), 1.0)

    def test_target_source_order(self):
        graph = g.graph(0, "entity")
        beta = [[0.0] * len(c.TYPES) for _ in c.TYPES]
        beta[0][g.slot(0, "power")] = math.log(2)
        state = dict(prior_shift=[0.0] * 4, beta=beta)
        score = rt.prior(graph, state)
        self.assertAlmostEqual(score[0][4] - score[4][0], math.log(2))
        self.assertEqual(rt.combine([[0, 1], [0.75, 0.25]], [[1, 3], [9, 7]]), [[9, 7], [3, 4]])
