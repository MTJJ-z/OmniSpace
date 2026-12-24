"""Matched parameter budgets, graph interventions and training integrity."""

from __future__ import annotations

import copy
import json
import unittest
from dataclasses import replace

import numpy as np
import torch

from experiments.rooms import families as pop
from experiments.rooms import fit, inputs, net
from omni import room_channels as c
from omni import room_graph as g


def pairs(design, part):
    x, y = pop.generate(pop.PILOT[0], design, part)
    return fit.Features.pack(inputs.resolve(x)), y.labels()


class Graphs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fit.setup()
        cls.x = torch.randn(c.LAYOUTS, c.COUNT, c.INPUT, generator=torch.Generator().manual_seed(37))
        cls.k = torch.arange(c.LAYOUTS)

    def test_same_trainable_variables_and_initialization(self):
        for variant in ("static", "weight", "gate"):
            a = net.build("entity_" + variant, 37)
            b = net.build("object_" + variant, 37)
            self.assertEqual(a.state_dict().keys(), b.state_dict().keys())
            for k, w in a.state_dict().items():
                torch.testing.assert_close(w, b.state_dict()[k], atol=0, rtol=0)

    def test_counts_and_single_edge_masks(self):
        for unit in ("entity", "object"):
            tab = net.tables(unit)
            self.assertEqual(tab.edges, tuple(n * (n - 1) for n in tab.size))
            for cut, (src, dst) in g.SINGLES.items():
                cut_tab = net.tables(unit, cut)
                self.assertEqual(cut_tab.size, tab.size)
                delta = tab.allowed ^ cut_tab.allowed
                self.assertEqual(delta.sum().item(), c.LAYOUTS)
                for i, d, s in delta.nonzero().tolist():
                    members = c.clusters(i, unit)
                    self.assertIn(src, members[s])
                    self.assertIn(dst, members[d])
            for cut in g.GROUPS:
                sizes = net.tables(unit, cut).size
                self.assertTrue(all(s < t for s, t in zip(sizes, tab.size, strict=True)))
            self.assertFalse(net.tables(unit, "all").allowed.any())

    def test_rebuilt_mask_and_prediction_independence(self):
        altered = self.x.clone()
        altered[:, c.MASKED, :] = 50
        for name in g.NEURAL:
            m = net.build(name, 37).eval()
            pre = net.forecast(m, self.x, self.k)
            post = net.forecast(m, altered, self.k)
            self.assertTrue(torch.equal(pre[:, 0], post[:, 0]))
            self.assertFalse(torch.equal(pre[:, 1:], post[:, 1:]))
            self.assertTrue(torch.equal(pre, net.forecast(m, self.x, self.k)))

    def test_no_path_from_removed_nodes_and_restoration(self):
        for name in ("entity_gate", "object_gate"):
            m = net.build(name, 37).eval()
            before = m(self.x, self.k)
            for group, columns in g.GROUPS.items():
                changed = self.x.clone()
                changed[:, columns, :] += 3
                self.assertTrue(torch.equal(m(self.x, self.k, group), m(changed, self.k, group)))
            self.assertTrue(torch.equal(before, m(self.x, self.k)))

    def test_attention_padding_and_no_edge_rows(self):
        for name in ("object_gate", "entity_weight", "object_static"):
            m = net.build(name, 37).eval()
            for cut in (None, "all", "meter", "cross_bath", "second_sensors"):
                trail = []
                scores = m(self.x, self.k, cut, trace=trail)
                self.assertTrue(torch.isfinite(scores).all())
                valid = net.tables(m.unit, cut).allowed.numpy()
                self.assertEqual(len(trail), g.DEPTH)
                for w in trail:
                    self.assertTrue((w[~valid] == 0).all())
                    np.testing.assert_allclose(w.sum(-1), valid.any(-1), atol=2e-6)

    def test_gate_is_conditioned_static_is_not(self):
        for variant in ("gate", "weight", "static"):
            m = net.build("object_" + variant, 71).eval()
            trace = []
            m(self.x, torch.zeros_like(self.k), trace=trace)
            w = trace[0]
            self.assertEqual(np.array_equal(w[1], w[2]), variant != "gate")

    def test_learned_parameters_update(self):
        m = net.build("object_gate", 37)
        before = m.beta.detach().clone()
        loss = net.forecast(m, self.x, self.k).square().mean()
        loss.backward()
        self.assertTrue((m.beta.grad.abs().sum() > 0).item())
        self.assertTrue((m.query[0].weight.grad.abs().sum() > 0).item())
        self.assertTrue((m.prior_shift.grad.abs().sum() > 0).item())
        torch.optim.Adam(m.parameters()).step()
        self.assertFalse(torch.equal(before, m.beta))

    def test_bad_cut_rejected(self):
        with self.assertRaises(ValueError):
            g.graph(0, "object", "missing")
        with self.assertRaises(ValueError):
            net.build("hybrid_gate", 7)
        with self.assertRaises(ValueError):
            net.build("dense", 7)(self.x, self.k, "all")


class Training(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fit.setup()
        cls.d = replace(
            pop.Design.pilot(), participants=12, review=6, calibration=8, nights=2, steps=3, batch=18
        )
        cls.data = pairs(cls.d, "fit")
        cls.cal = pairs(cls.d, "calibrate")

    def test_reproducible_update_sequence(self):
        out, cost = fit.fit("entity_gate", 81, self.d, *self.data, *self.cal)
        again, c = fit.fit("entity_gate", 81, self.d, *self.data, *self.cal)
        self.assertEqual(cost["log"], c["log"])
        self.assertEqual(cost["examples"], self.d.steps * self.d.batch)
        self.assertEqual(out, again)
        changed = copy.deepcopy(out)
        changed["schema"] = "invalid"
        with self.assertRaises(ValueError):
            fit.Predictor(changed)

    def test_missing_targets_are_not_zero(self):
        x, y = self.data
        model, _ = fit.fit("mean", 81, self.d, x, y, *self.cal)
        self.assertTrue((~np.isfinite(y)).any())
        for i in range(y.shape[1]):
            p = (np.nansum(y[:, i]) + 1) / (np.isfinite(y[:, i]).sum() + 2)
            self.assertAlmostEqual(model["rate"][i], p)
        invalid = y.copy()
        invalid[0, 0] = 2
        with self.assertRaises(ValueError):
            fit.fit("mean", 81, self.d, x, invalid, *self.cal)

    def test_round_trip_scores_and_no_hidden_target(self):
        x = self.cal[0]
        x2 = replace(x, x=x.x.copy())
        x2.x[:, c.MASKED, :] = 1.0
        for name in ("object_gate", "linear", "mean", "persist", "trees"):
            model, _ = fit.fit(name, 61, self.d, *self.data, *self.cal)
            b = fit.Predictor(json.loads(json.dumps(model, allow_nan=False)))
            p = b(x)
            self.assertTrue(np.isfinite(p).all())
            self.assertTrue(((p >= 0) & (p <= 1)).all())
            np.testing.assert_array_equal(p[:, 0], b(x2)[:, 0])
            np.testing.assert_array_equal(p, fit.Predictor(model)(x))
