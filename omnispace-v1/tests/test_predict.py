import unittest
from copy import deepcopy

from omni.light import score_light
from omni.net_runtime import score_graph
from omni.predict import _evaluate, _index, _weight, defaults, identifiers, infer, prepare, study
from omni.series import ACTION, HIDDEN_INDEX, INTENT, frame, sequence


def cut():
    return sequence(
        [frame(dict(playing=True, temperature=23, heating=False, return30=False)) for _ in range(4)],
        [
            frame(
                dict(
                    heating=True, bath_occupied=False, water=False, playing=play, end_age=12, power=1100
                )
            )
            for play in (False, False, True)
        ],
    )


class FrozenInference(unittest.TestCase):
    def test_all_exports(self):
        result = study()
        self.assertEqual((result["default"], result["diagnostic"]), defaults())
        self.assertEqual(len(identifiers()), 15)
        self.assertEqual(set(result["order"]), set(identifiers()))
        for key in identifiers():
            with self.subTest(model=key):
                model = _weight(key)
                series = cut()
                state = prepare(series, key)
                for action in ACTION:
                    fn = score_graph if model["format"] == "graph-v1" else score_light
                    direct = fn(
                        model,
                        series,
                        action,
                        calibrated=_index()["models"][key]["mode"] == "calibrated",
                    )
                    self.assertEqual(_evaluate(state.fork(), key, action), direct)
        self.assertEqual(result["models"][result["default"]]["n"], 1)

    def test_isolated_branches(self):
        x = cut()
        before = deepcopy(x)
        actual = prepare(x, "object_gate")
        a, b = actual.fork(), actual.fork()
        a.latent["context"][0] = 999
        a.inputs[0][-1][0] = 1
        a.hypotheses.append("corrupted")
        self.assertNotEqual(a, b)
        self.assertEqual(actual, b)
        left = infer(x, "object_gate", allowed=ACTION, head="frozen")
        right = infer(x, "object_gate", allowed=ACTION[::-1], head="frozen")
        self.assertEqual(left, right)
        self.assertEqual(x, before)
        self.assertIsNone(left["future"]["heat_only"]["self30m"])
        self.assertIsNone(left["future"]["remind"]["self_minutes"])
        self.assertIsNotNone(left["future"]["quiet"]["self30m"])
        self.assertEqual(set(left["intent"]), set(INTENT))

    def test_masking(self):
        obs = cut()
        for model in (defaults()[0], "object_gate", "entity_gate"):
            alt = deepcopy(obs)
            for step in alt:
                for i in HIDDEN_INDEX:
                    step[i] = [0.8, 1, 0.6, 0]
            self.assertEqual(infer(obs, model)["typical"], infer(alt, model)["typical"])
        self.assertEqual(infer(obs, "object_gate", edges=[5])["gates"][5], 0)
        self.assertGreater(infer(obs, "object_gate")["gates"][5], 0)

    def test_degradation(self):
        x = cut()
        for params in (
            {"fail": True},
            {"model": "not-real"},
            {"model": "../../no"},
            {"model": "trees", "edges": [1]},
        ):
            self.assertFalse(infer(x, **params)["available"])
        self.assertIsNone(infer(x, known=False)["intent"])
        self.assertIsNone(infer(x, known=False)["future"]["quiet"]["self30m"])
        with self.assertRaises(ValueError):
            infer(x, allowed=("heat_only",))
        with self.assertRaises(ValueError):
            infer(x, edges=[9999])
        x[-1][0][0] = float("nan")
        self.assertFalse(infer(x)["available"])
