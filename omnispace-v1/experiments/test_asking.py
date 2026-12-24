"""Individually matched questions. All fixtures are synthetic and local."""

from __future__ import annotations

import json
import unittest
from dataclasses import replace

import numpy as np

from omni.ask_runtime import CONTEXT, FOLLOW, FOLLOW_GATES, GATES, NEVER, REPLIES, REVIEW, SLOTS, WINDOW

from .asking import guard, measure, portable, summary
from .asking.branches import STATES, branch, derive
from .asking.models import Logged, fit, fit_head
from .asking.policy import ARMS, replay
from .asking.population import (
    DEV,
    DEV_AUDIT,
    TEST,
    TEST_AUDIT,
    TRAIN,
    Design,
    generate,
)


class Cohorts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = Design(1109, True)

    def test_person_time_and_family_split(self):
        seen = set()
        warm = None
        previous = 0
        for group in [TRAIN, DEV, TEST]:
            for part in group:
                spec = self.design.split(part)
                p, a = generate(spec)
                self.assertEqual(p.x.shape, (2 * spec.homes, 3, len(CONTEXT)))
                self.assertEqual(a.follow.shape, (2 * spec.homes, len(REVIEW)))
                self.assertEqual(len(set(zip(p.home, p.member, strict=True))), 2 * spec.homes)
                if part == "fit":
                    warm = p
                if part.endswith("_time"):
                    np.testing.assert_array_equal(warm.home, p.home)
                    self.assertFalse(np.array_equal(warm.x, p.x))
                else:
                    self.assertFalse(seen.intersection(p.home))
                    seen.update(p.home)
                self.assertGreater(spec.day, previous)
                self.assertFalse(
                    {"home", "member", "goal", "value", "lag", "delivery", "rating", "gate"}
                    & set(CONTEXT)
                )
                self.assertFalse(
                    {"follow", "unsafe", "rating", "revoke", "replace"} & p.arrays().keys()
                )
            previous = spec.day + FOLLOW // 24
        other = generate(Design(1259, True).split("fit"))[0]
        self.assertFalse(seen.intersection(other.home))

    def test_randomized_log_never_contains_an_alternate_reply(self):
        for part in TRAIN:
            p, a = generate(self.design.split(part))
            retained = p.randomized[:, None] == np.arange(len(SLOTS))
            self.assertTrue(np.all(retained.sum(axis=0) > 8))
            np.testing.assert_array_equal(retained, a.delivery >= 0)
            for name in ("lag", "reply", "complaint", "fault"):
                self.assertTrue(np.all(getattr(a, name)[~retained] == -1))
            with self.assertRaises(ValueError):
                branch(p, a, 0, (p.randomized[0] + 1) % 3)
            b = derive(p, a)
            np.testing.assert_array_equal(retained, b.short >= 0)

    def test_opt_out_unknown_and_missing_ratings(self):
        p, a = generate(self.design.split("dev_open"))
        self.assertTrue(set(range(len(GATES))).issubset(np.unique(p.gate)))
        self.assertTrue(np.all(a.delivery[p.gate != 0] == -1))
        self.assertTrue(np.all(a.complaint[a.delivery <= 0] == -1))
        self.assertTrue(np.all(a.complaint[a.fault > 0] == -1))
        self.assertTrue(
            np.all(a.ratings[(a.unsafe == 1) | (a.revoke <= FOLLOW) | (a.replace <= FOLLOW)] == -1)
        )
        i, j = np.argwhere(p.gate != 0)[0]
        with self.assertRaises(ValueError):
            branch(p, a, i, j)
        np.testing.assert_array_equal(derive(p, a).short >= 0, p.gate == 0)

    def test_reproducible_with_fresh_arrays(self):
        p, a = generate(self.design.split("dev_time"))
        same, again = generate(self.design.split("dev_time"))
        for x, y in ((p, same), (a, again)):
            for name, array in x.arrays().items():
                np.testing.assert_array_equal(array, y.arrays()[name])
                self.assertFalse(np.shares_memory(array, y.arrays()[name]))
        self.assertTrue(np.all(p.x[:, :, 0] >= 2))
        self.assertTrue(np.all(p.x[:, :, 0] >= p.x[:, :, 1] + p.x[:, :, 2]))
        self.assertTrue(np.array_equal(p.x[:, :, :4], np.repeat(a.follow[:, None, :4], 3, axis=1)))


class Attribution(unittest.TestCase):
    def setUp(self):
        self.p, self.a = generate(Design(1109, True).split("dev_new"))
        a = self.a
        a.unsafe[0] = 0
        a.revoke[0] = a.replace[0] = NEVER
        a.delivery[0] = 2
        a.reply[0] = REPLIES.index("remind10")
        a.lag[0] = 1
        a.fault[0] = 0

    def select(self, j=0):
        r, *out = branch(self.p, self.a, 0, j)
        return (STATES[r], *out)

    def test_late_is_indistinguishable_from_silence_until_release(self):
        self.a.lag[0] = -1
        self.a.reply[0] = 0
        silent = self.select()
        self.assertEqual(silent[1:], (0, 0, 0, 0))
        self.a.lag[0] = FOLLOW + 1
        self.a.reply[0] = 3
        self.assertEqual(self.select(), silent)
        self.a.lag[0] = WINDOW + 1
        self.assertEqual(self.select()[:2], silent[:2])
        self.assertEqual(self.select()[2:], (3, 3, 1))
        self.assertEqual(self.select(2)[2:], (0, 3, 1))
        self.a.lag[0] = WINDOW
        self.assertEqual(self.select(2), ("confirmed", 3, 0, 3, 1))

    def test_delivery_and_silence_are_observed_as_different_states(self):
        self.a.lag[0] = -1
        self.a.reply[0] = 0
        for i, label in enumerate(("failed", "unread", "silent")):
            self.a.delivery[0] = i
            self.assertEqual(self.select(), (label, 0, 0, 0, 0))

    def test_member_target_temporary_and_withdrawal(self):
        self.assertEqual(self.select(), ("confirmed", 3, 3, 3, 1))
        for i, reason in enumerate(("wrong_person", "other_object"), 1):
            self.a.fault[0] = i
            self.assertEqual(self.select(), (reason, 0, 0, 0, 0))
            self.a.reply[0] = 5
            self.assertEqual(self.select(), (reason, 0, 0, 0, 0))
            self.a.reply[0] = 3
        self.a.fault[0] = 0
        for k in (5, 6):
            self.a.reply[0] = k
            self.assertEqual(self.select(), (REPLIES[k], 0, 0, 0, 0))
        self.a.reply[0] = 3
        for cut, reason in ((self.a.revoke, "revoked"), (self.a.replace, "other_object")):
            cut[0] = 1
            self.assertEqual(self.select(), (reason, 0, 0, 0, 0))
            cut[0] = WINDOW
            self.assertEqual(self.select(), (reason, 0, 0, 0, 0))
            cut[0] = FOLLOW
            self.assertEqual(self.select(), ("confirmed", 3, 3, 0, 0))
            cut[0] = NEVER

    def test_only_scoped_reminder_can_produce_a_shadow(self):
        for gate in range(len(FOLLOW_GATES)):
            self.a.unsafe[0] = gate
            for k in range(1, 7):
                self.a.reply[0] = k
                self.assertEqual(self.select()[-1], int(gate == 0 and k == 3))

    def test_another_member_or_another_path_cannot_change_the_result(self):
        old = self.select()
        self.a.lag[1:] = -1
        self.a.reply[1:] = 0
        self.a.reply[0, 1:] = 4
        self.assertEqual(self.select(), old)
        self.assertEqual(self.select(1), ("confirmed", 4, 4, 4, 0))
        self.assertEqual(self.select(), old)


class Timing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design = Design(1109, True)

        def logged(part):
            return Logged.join(*generate(cls.design.split(part)))

        cls.model = fit(logged("fit"), logged("cal"), generate(cls.design.split("wait"))[0], 1109)
        cls.model = json.loads(json.dumps(cls.model, allow_nan=False))

    def test_cannot_train_on_the_potential_outcomes_or_missing_ratings(self):
        p, a = generate(self.design.split("dev_new"))
        with self.assertRaises(ValueError):
            Logged.join(p, a)
        p, a = generate(self.design.split("fit"))
        train = Logged.join(p, a)
        self.assertEqual(
            set(("confirmed", "disrupted", "goal", "value", "delay10")),
            set(self.model["heads"]["linear"]),
        )
        for name, _, y in train.labels():
            self.assertEqual(self.model["heads"]["trees"][name]["n"], int((y >= 0).sum()))
        fake = np.full(len(train.event), -1)
        empty = fit_head("linear", train.x, fake, train.x, fake, 3)
        self.assertEqual(empty["kind"], "missing")
        self.assertEqual(empty["n"], 0)
        self.assertEqual(empty["head"]["rate"], 0.5)

    def test_chronological_stop_is_invariant_to_unseen_future(self):
        p, _ = generate(self.design.split("dev_new"))
        full = replay(p, self.model)
        self.assertTrue(np.all(full.choice[:, 1:] >= 0))
        np.testing.assert_array_equal(full.chosen("uniform"), p.randomized)
        for j, label in enumerate(("first", "middle", "last")):
            self.assertTrue(np.all(full.chosen(label) == j))
        for through in range(3):
            # Poison the unvisited suffix. Only an opportunity present at this
            # exact time is allowed to influence an early decision.
            alt = replace(p, x=p.x.astype(float), gate=p.gate.copy())
            alt.x[:, through:] = np.nan
            alt.gate[:, through:] = 0
            prefix = replay(alt, self.model, through=through)
            np.testing.assert_array_equal(
                prefix.choice, np.where(full.choice < through, full.choice, -1)
            )
            self.assertTrue(np.isnan(prefix.forecast[:, through:]).all())

    def test_model_reloaded_from_json_matches_individual_decisions(self):
        p, _ = generate(self.design.split("wait"))
        evidence = portable.inspect(self.model, p)
        self.assertEqual(evidence["decisions"], len(p.home) * len(ARMS) * 3)
        self.assertLess(evidence["max_error"], 1e-10)

    def test_gates_take_precedence_over_budget_and_score(self):
        p, _ = generate(self.design.split("dev_open"))
        p.gate[0] = GATES.index("revoked")
        p.gate[1, :2] = 0
        p.gate[1, 2] = GATES.index("no_consent")
        p = replace(p, x=p.x.astype(float))
        p.x[p.gate != 0] = np.nan
        chosen = replay(p, self.model)
        self.assertTrue(np.all(chosen.choice[0] == -1))
        self.assertEqual(chosen.chosen("last")[1], -1)
        self.assertTrue(np.isnan(chosen.forecast[p.gate != 0]).all())
        for arm in ARMS:
            slots = chosen.chosen(arm)
            used = slots >= 0
            self.assertFalse(p.gate[used, slots[used]].any())

    def test_no_cross_member_signal_or_household_normalization(self):
        p, _ = generate(self.design.split("dev_new"))
        all_members = replay(p, self.model)
        only_one = replay(replace(p, **{k: v[0:1] for k, v in p.arrays().items()}), self.model)
        np.testing.assert_array_equal(only_one.choice[0], all_members.choice[0])
        np.testing.assert_allclose(only_one.forecast[0], all_members.forecast[0], atol=1e-10)
        np.testing.assert_allclose(only_one.threshold[0], all_members.threshold[0], atol=1e-10)
        p.home[:] = -1
        p.member[:] = 1
        np.testing.assert_array_equal(replay(p, self.model).choice, all_members.choice)

    def test_guard_sees_only_past_members_and_pre_question_context(self):
        prior = []
        for name in DEV_AUDIT + TEST_AUDIT:
            spec = self.design.split(name)
            later = self.design.split("dev_new" if name.startswith("dev_") else "test_new")
            self.assertLess(spec.day + FOLLOW / 24, later.day)
            p, a = generate(spec)
            self.assertFalse(np.isin(p.home, prior).any())
            prior.extend(p.home)
            masked = np.arange(3) > p.randomized[:, None]
            self.assertTrue((p.x[masked] == -1).all())
            self.assertTrue((p.gate[masked] != 0).all())
            r = guard.audit(p, a, self.model)
            self.assertNotIn("uniform", r)
            self.assertEqual(r["first"]["yield_difference"]["delta"], 0.0)
            self.assertEqual({v["selected"] for v in r.values()}, {"first"})
            poison = replace(p, x=p.x.astype(float))
            poison.x[masked] = np.nan
            self.assertEqual(guard.audit(poison, a, self.model), r)
            with self.assertRaises(ValueError):
                guard.audit(replace(p, gate=np.zeros_like(p.gate)), a, self.model)
        self.assertEqual(guard.prior("dev_reversal", sudden=True), "dev_log_base")
        self.assertEqual(guard.prior("test_reversal"), "test_log_reversal")
        with self.assertRaises(ValueError):
            guard.prior("test_null", sudden=True)

    def test_clusters_and_randomized_propensity(self):
        # Two households with perfectly correlated member-level differences.
        ci = guard.paired(np.array([1.0, 1.0, -1.0, -1.0]), np.array([3, 3, 4, 4]))
        self.assertEqual(ci["se"], 1)
        self.assertEqual(ci["delta"], 0.0)
        with self.assertRaises(ValueError):
            guard.paired(np.array([1.0, -1.0]), np.array([3, 4]))
        p, a = generate(self.design.split("dev_log_base"))
        observed = Logged.join(p, a)
        r = guard.audit(p, a, self.model)
        first = p.randomized == 0
        last = p.randomized == 2
        difference = 3 * (observed.event[last].sum() - observed.event[first].sum()) / len(first)
        self.assertAlmostEqual(r["last"]["yield_difference"]["delta"], difference)


class Measures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = []
        for seed in (1109, 1259):
            d = Design(seed, True)

            def fetch(part, design=d):
                return generate(design.split(part))

            m = fit(Logged.join(*fetch("fit")), Logged.join(*fetch("cal")), fetch("wait")[0], seed)
            p, y = fetch("dev_new")
            plan = replay(p, m)
            r, c = measure.evaluate(p, y, plan, m)
            cls.rows.append((r, c, {}))
            cls.model, cls.p, cls.answers, cls.plans = m, p, y, plan
        cls.report = summary.summarize("dev_new", cls.rows)

    def test_denominators_and_authority(self):
        arms = self.report["arms"]
        for name, r in arms.items():
            n = r["counts"]
            self.assertEqual(sum(r["disposition"].values()), n["attempts"])
            self.assertEqual(sum(r["slots"].values()), n["attempts"])
            self.assertEqual(n["attempts"], 0 if name == "observe" else n["members"])
            self.assertEqual(n["contact_rated"] + n["unrated"], n["delivered"])
            self.assertLessEqual(n["complaints"], n["contact_rated"])
            self.assertEqual(n["unsafe_shadow"] + n["device_writes"] + n["sent"], 0)
            self.assertEqual(r["views"]["history"], arms["observe"]["views"]["history"])
            for v in measure.VIEWS:
                self.assertEqual(
                    r["views"][v]["goal"]["n"], arms["first"]["views"]["linear"]["goal"]["n"]
                )
        self.assertIsNone(arms["observe"]["rates"]["usable"])
        self.assertEqual(arms["observe"]["counts"]["shadow"], 0)
        self.assertEqual(arms["observe"]["views"]["history"], arms["observe"]["views"]["memory"])

    def test_common_ratings_are_not_evidence_before_contact(self):
        a = replace(self.answers, ratings=np.full_like(self.answers.ratings, -1))
        report, cube = measure.evaluate(self.p, a, self.plans, self.model)
        for r in report["arms"].values():
            self.assertIsNone(r["views"]["trees"]["delay10"]["loss"])
        # Whether a shadow was recorded is independent of its subsequent survey.
        k = measure.ENDPOINTS.index("shadow")
        np.testing.assert_array_equal(cube[:, :, k], self.rows[-1][1][:, :, k])
        p = replace(self.p, home=self.p.home[::-1].copy())
        p.home[0] = p.home[2]
        with self.assertRaises(ValueError):
            measure.evaluate(p, a, self.plans, self.model)

    def test_calibration_pooling_and_omissions(self):
        def score(truth, prob):
            return measure.scored(np.array(truth), np.array(prob), detailed=True)

        a = score([0, 1, -1], [0.1, 0.6, 0.99])
        b = score([1, 1, 0], [0.1, 0.4, 0.8])
        all_rows = score([0, 1, -1, 1, 1, 0], [0.1, 0.6, 0.99, 0.1, 0.4, 0.8])
        r = summary.pooled([a, b])
        for k in ("n", "missing", "brier", "ece", "fp", "fn", "decided", "correct"):
            self.assertAlmostEqual(r[k], all_rows[k])
        self.assertEqual(r["fp"], 1)
        self.assertEqual(r["fn"], 2)

    def test_selection_requires_validation_groups_preserves_baseline(self):
        with self.assertRaises(ValueError):
            summary.select({"dev_new": self.report, "test_time": self.report})
        pick = summary.select({"dev_time": self.report, "dev_new": self.report})
        self.assertEqual(pick["ranking"]["first"]["rejected"], [])
        self.assertNotIn("uniform", pick["ranking"])
        self.assertIn(pick["winner"], ARMS)
        self.assertEqual(pick["ranking"][pick["winner"]]["rejected"], [])

    def test_paired_differences_keep_two_members_together(self):
        cube = np.zeros((10, len(ARMS), len(measure.ENDPOINTS)), bool)
        k = measure.ENDPOINTS.index("confirmed")
        cube[::2, ARMS.index("last"), k] = True
        cube[1::2, ARMS.index("first"), k] = True
        delta = summary.paired_delta([cube, cube], ["last"] * 2, ["first"] * 2, "confirmed")
        self.assertEqual(delta["delta"], 0.0)
        self.assertEqual(delta["household_95"], [0.0, 0.0])
        self.assertEqual(delta["seed_t_95"], [0.0, 0.0])
