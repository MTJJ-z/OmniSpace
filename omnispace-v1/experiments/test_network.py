import unittest

import numpy as np
import torch

from omni.graph import VARIANTS, topology
from omni.net_runtime import score_graph
from omni.series import ACTION, FIELDS, HIDDEN_INDEX, NAMES, RELATIONS, STEPS, TASKS

from .network import Forecast, objective


class GraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        x = np.random.default_rng(50).normal(0, 0.5, (8, STEPS, len(NAMES), len(FIELDS))).astype("f")
        x[:, :, :, 1] = (x[:, :, :, 1] > 0).astype("f")
        x[:, :, :, 2] = x[:, :, :, 2].clip(0, 1)
        cls.x = x
        cls.a = np.arange(len(x)) % 3

    def test_topology(self):
        for kind in ("object", "entity"):
            m, p, e = topology(kind)
            self.assertEqual({r[2] for r in e}, set(range(len(RELATIONS))))
            self.assertEqual(len(e), len({(a, b) for a, b, *_ in e}))
            self.assertEqual(len(m), len(NAMES))
            np.testing.assert_allclose(np.sum(p, axis=1), 1)
            for target in set(r[1] for r in e):
                self.assertAlmostEqual(sum(r[4] for r in e if r[1] == target), 1)

    def test_match_control_initialization(self):
        torch.manual_seed(27)
        reference = Forecast("object_static").state_dict()
        for v in VARIANTS[1:]:
            torch.manual_seed(27)
            new = Forecast(v).state_dict()
            for k in set(reference) & set(new):
                self.assertTrue(torch.equal(reference[k], new[k]))

    def test_predictions(self):
        torch.manual_seed(300)
        for name in VARIANTS:
            with self.subTest(name=name):
                model = Forecast(name)
                export = model.export()
                x, a = self.x, self.a
                before = x.copy()
                result = model.predict(x, a)
                np.testing.assert_array_equal(x, before)
                np.testing.assert_array_equal(result, Forecast.restore(export).predict(x, a))
                altered = x.copy()
                altered[:, :, HIDDEN_INDEX] = -2
                np.testing.assert_array_equal(result[:, 0], model.predict(altered, a)[:, 0])
                np.testing.assert_array_equal(
                    result[:, [0, -3, -2, -1]], model.predict(x, (a + 1) % 3)[:, [0, -3, -2, -1]]
                )
                for edges in ((), (0,), (7, 12, 13, 14)):
                    gates = {}
                    portable = [
                        list(
                            score_graph(
                                export, row, ACTION[act], calibrated=False, edge_drop=edges, gates=gates
                            ).values()
                        )
                        for row, act in zip(x.tolist(), a, strict=True)
                    ]
                    expected = model.predict(x, a, edge_drop=edges)
                    np.testing.assert_allclose(portable, expected, atol=1e-6)
                    if name not in ("object_local", "dense"):
                        self.assertEqual(len(gates), len(RELATIONS))
                        self.assertTrue(all(gates[e] == 0 for e in edges))
                        self.assertTrue(all(gates[e] > 0 for e in gates.keys() - set(edges)))
                    else:
                        self.assertFalse(gates)

    def test_training_boundaries(self):
        model = Forecast("object_gate")
        labels = torch.full((len(self.x), len(TASKS)), float("nan"))
        z = model(torch.tensor(self.x), torch.tensor(self.a))
        loss, impact = objective(z, labels)
        self.assertEqual(float(loss.detach() + impact.detach()), 0)
        labels[:, -3:] = 1
        _, impact = objective(z, labels)
        impact.backward()
        # Supervision on statements cannot modify state representations.
        self.assertTrue(
            all(p.grad is None or not torch.count_nonzero(p.grad) for p in model.encoder.parameters())
        )
        self.assertGreater(sum(p.grad.abs().sum() for p in model.intent.parameters()), 0)
        model.zero_grad()
        labels[:, :3] = 0
        loss, _ = objective(model(torch.tensor(self.x), torch.tensor(self.a)), labels)
        loss.backward()
        for k in ("beta", "fresh", "emit.weight", "receive.weight"):
            self.assertGreater(dict(model.encoder.named_parameters())[k].grad.abs().sum(), 0)

    def test_dynamic_values_depend_on_evidence(self):
        net = Forecast("object_gate").eval()
        monitor = []
        net.predict(self.x, self.a, monitor=monitor, edge_drop=(0, 1))
        self.assertEqual(len(monitor), 2)
        self.assertFalse(monitor[0][:, :2].any())
        self.assertGreater(monitor[0][:, 2:].std(dim=0).mean(), 0)
