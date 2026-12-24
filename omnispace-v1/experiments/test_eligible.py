"""Use only pilot events. Do not load previously evaluated D2 episodes."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from experiments.d2 import models, portable
from experiments.d2 import population as original
from experiments.d2 import score as legacy
from experiments.eligible import audit, policy, population, run, score
from omni.d2 import SLOTS
from omni.d2_policy import ARMS


def pilot(seed=6173, group="new"):
    cohort = population.Cohort(seed, group)
    stream, log, hidden = population.generate(cohort)
    return seed, stream, policy.decide(stream, policy.frozen(cohort.model)), log, hidden


class StreamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohort = population.Cohort(6173, "busy")
        _, cls.stream, cls.plans, cls.log, cls.truth = pilot(group="busy")
        cls.model = policy.frozen(cls.cohort.model)

    def test_fresh_noise_and_reserved_later_cohort(self):
        for noise in population.FORMAL:
            c = population.Cohort(noise, "later")
            config = original.Design(c.model)
            homes = set(range(c.wave.first, c.wave.first + c.wave.homes))
            for old in ["train", "dev_time", "test_time"]:
                start, n, date = config.cohort(old)
                previous = set(range(start, start + n))
                if old == "train":
                    self.assertLessEqual(homes, previous)
                else:
                    self.assertTrue(homes.isdisjoint(previous))
                self.assertLess(date + 42 * 3 + 15, c.wave.start)
        all_homes = set()
        for seed in population.PILOT:
            for group in population.GROUPS:
                c = population.Cohort(seed, group)
                stream, _, _ = population.generate(c)
                self.assertTrue(all_homes.isdisjoint(stream.home))
                all_homes.update(stream.home)
                self.assertEqual(len(np.unique(stream.home)), c.homes)

    def test_reproducible_and_no_alias(self):
        s = self.stream
        for original_table, new in zip(
            (s, self.log, self.truth), population.generate(self.cohort), strict=True
        ):
            for k, v in original_table.export().items():
                np.testing.assert_array_equal(v, new.export()[k])
        self.assertFalse(np.shares_memory(self.truth.quiet, self.truth.remind))
        self.assertFalse(np.shares_memory(self.truth.quiet, self.log.timing))
        self.assertFalse(np.shares_memory(self.truth.remind, self.log.timing))
        self.assertTrue(np.isnan(self.log.rating[~self.log.assigned]).all())
        self.assertTrue(np.isnan(self.log.rating[self.log.route < 3]).all())
        self.assertEqual(np.count_nonzero(s.reason == 0), self.cohort.homes * 2 * SLOTS)

    def test_no_context_on_veto(self):
        calendar = self.stream.calendar()
        blocked = calendar.gate != 0
        self.assertTrue(blocked.any())
        self.assertTrue(np.all(calendar.x[blocked] == 0))
        poisoned = calendar.x.astype(np.int32)
        poisoned[blocked] = 999999
        replay = models.replay(replace(calendar, x=poisoned), self.model)
        np.testing.assert_array_equal(replay.selected, self.plans.calendar)
        for a in (replay.q0, replay.q1, replay.appraisal):
            self.assertTrue(np.isnan(a[blocked]).all())
        with self.assertRaises(ValueError):
            choice = self.plans.calendar.copy()
            i, k = np.argwhere(blocked)[0]
            choice[i, 0] = k
            policy.validate(self.stream, replace(self.plans, calendar=choice))

    def test_never_use_a_future_or_another_member(self):
        for panel, final in [
            (self.stream.calendar(), self.plans.calendar),
            (self.stream.passed(), self.plans.eligible),
        ]:
            for t in range(1, SLOTS + 1):
                # All other people, dates, identities, and future rows can disappear.
                small = replace(panel, **{k: v[:8].copy() for k, v in panel.export().items()})
                small.home[:] = 0
                small.person[:] = 0
                small.day[:] = 0
                small.x[:, t:] = 0
                small.gate[:, t:] = 2
                early = models.replay(small, self.model, through=t)
                expected = final[:8]
                np.testing.assert_array_equal(early.selected, np.where(expected < t, expected, -1))

    def test_same_night_same_scores_and_one_action(self):
        s = self.stream
        cal = s.calendar()
        dates = s.positions()
        i, j = np.nonzero(dates < SLOTS)
        t = dates[i, j]
        np.testing.assert_array_equal(cal.x[i, t], s.x[i, j])
        np.testing.assert_array_equal(cal.day[i, t], s.day[i, j])
        np.testing.assert_array_equal(self.plans.attempt(s, "calendar"), self.plans.calendar)
        self.assertTrue((self.plans.eligible >= 0).all())
        self.assertTrue((self.plans.attempt(s, "eligible") >= SLOTS).any())
        self.assertTrue((self.plans.calendar < 0).any())
        for panel in (s.passed(), s.calendar()):
            small = replace(panel, **{k: v[:12] for k, v in panel.export().items()})
            probe = portable.inspect(small, self.model, limit=12)
            self.assertLess(probe["max_abs"], 1e-10)
            self.assertEqual(probe["trajectories"], 12 * len(ARMS))

    def test_fail_instead_of_backfilling(self):
        stream = self.stream
        code = stream.reason.copy()
        code[0, stream.positions()[0, -1]] = 2
        for modified in (
            replace(stream, reason=code),
            replace(stream, x=stream.x[:, :-1]),
            replace(stream, day=stream.day + 7),
            replace(stream, person=1 - stream.person),
            replace(stream, reason=np.pad(stream.reason, ((0, 0), (0, 1)), constant_values=3)),
        ):
            with self.assertRaises(ValueError):
                population.check(modified, self.cohort)
        invalid = self.plans.eligible.copy()
        invalid[0, 1] = -1
        with self.assertRaises(ValueError):
            policy.validate(stream, replace(self.plans, eligible=invalid))


class Comparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = [pilot(seed) for seed in population.PILOT]
        cls.inputs = [p[:-1] for p in cls.parts]
        cls.report = score.evaluate(cls.inputs)

    def test_reproduces_prior_estimates_on_the_same_rows(self):
        legacy_report = legacy.evaluate(
            [(n, s.passed(), plan.normal(), log) for n, s, plan, log in self.inputs]
        )
        self.assertEqual(self.report["fits"], legacy_report["fits"])
        for name in ARMS:
            row = self.report["eligible"]["arms"][name]
            before = legacy_report["arms"][name]
            for key in ("planned", "estimates", "ratings", "support", "outage", "survey", "reached"):
                self.assertEqual(row[key], before[key])
            self.assertEqual(row["planned"], self.report["people"])
            self.assertEqual(
                row["planned"] - row["elapsed"]["after_four"],
                self.report["by_four"]["arms"][name]["planned"],
            )

    def test_cost_decomposition_and_common_outcomes(self):
        for mode in score.MODES:
            report = self.report[mode]
            delta = report["arms"]["linear"]["vs_agent"]
            sub = report["contrast"]["pieces"]
            self.assertAlmostEqual(
                delta["effect"]["mean"], sum(v["contribution"]["mean"] for v in sub.values())
            )
            self.assertEqual(sub["neither"]["contribution"]["mean"], 0)
            lower, upper = report["contrast"]["missing_range"]
            self.assertLessEqual(lower, delta["complaints"]["mean"])
            self.assertGreaterEqual(upper, delta["complaints"]["mean"])
            if mode == "eligible":
                self.assertEqual(sub["both"]["people"], self.report["people"])
        same = []
        for seed, stream, plan, log in self.inputs:
            picks = plan.eligible.copy()
            picks[:, ARMS.index("linear")] = picks[:, ARMS.index("agent")]
            same.append((seed, stream, replace(plan, eligible=picks), log))
        row = score.evaluate(same)["eligible"]
        self.assertEqual(row["contrast"]["missing_range"], [0, 0])
        for change in row["arms"]["linear"]["vs_agent"].values():
            self.assertEqual(change["mean"], 0)

    def test_audit_does_not_change_results_or_label_unknowns(self):
        before = json.dumps(self.report, allow_nan=False)
        truth = audit.inspect(self.parts, self.report)
        self.assertEqual(before, json.dumps(self.report, allow_nan=False))
        for mode in score.MODES:
            group = truth[mode]
            for k, v in group["arms"].items():
                self.assertEqual(v["shorter"] + v["unchanged"] + v["longer"], v["attempts"])
                self.assertEqual(v["caught"] + v["missed"], group["potential"])
                self.assertEqual(v["rare_caught"] + v["rare_missed"], group["rare_potential"])
                self.assertLessEqual(v["unwelcome"], v["delivered"])
                self.assertEqual(v["attempts"], self.report[mode]["arms"][k]["planned"])

    def test_both_intervals_and_both_limits_matter(self):
        def interval(lo, hi):
            return {k: [lo, hi] for k in score.INTERVALS}

        row = {
            "effect": interval(0.2, 2),
            "complaints": interval(-0.01, 0.01),
            "ceiling": interval(-0.01, 0.015),
        }
        trial = {"eligible": {"arms": {"linear": {"vs_agent": row}}}}
        self.assertTrue(score.conclusion(trial)["passes_simulated_check"])
        self.assertFalse(score.conclusion(trial)["operational"])
        for which in score.INTERVALS:
            for key, index, value in [
                ("effect", 0, 0),
                ("complaints", 1, 0.0101),
                ("ceiling", 1, 0.0151),
            ]:
                with self.subTest(which=which, key=key):
                    initial = row[key][which][index]
                    row[key][which][index] = value
                    self.assertFalse(score.conclusion(trial)["passes_simulated_check"])
                    row[key][which][index] = initial

    def test_null_has_zero_true_gain(self):
        _, _, _, log, hidden = pilot(group="null")
        np.testing.assert_array_equal(hidden.quiet, hidden.remind)
        np.testing.assert_array_equal(hidden.quiet, log.timing)


class Receipts(unittest.TestCase):
    def test_separated_readers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            test = run.Study(root, pilot=True)
            with self.assertRaises(ValueError):
                test.plan()
            test.seal()
            with self.assertRaises(ValueError):
                test.reveal()
            with self.assertRaises(ValueError):
                run.Study(root, pilot=False).open("plan")
            reads = []
            original_reader = run.arrays

            def spy(path, expected):
                reads.append(path.stem)
                return original_reader(path, expected)

            with patch.object(run, "arrays", spy):
                test.plan()
                self.assertEqual(set(reads), {"stream"})
                with self.assertRaises(ValueError):
                    test.load(6173, "new", "log")
                with self.assertRaises(ValueError):
                    test.load(6173, "new", "hidden")
                reads.clear()
                test.estimate()
                self.assertEqual(set(reads), {"stream", "choices", "log"})
                with self.assertRaises(ValueError):
                    test.load(6173, "new", "hidden")
                with self.assertRaises(ValueError):
                    test.verify()
                observed = (root / "observed.json").read_bytes()
                reads.clear()
                digest = test.reveal()
                self.assertEqual(set(reads), {"stream", "choices", "log", "hidden"})
                self.assertEqual(test.verify(), digest)
                self.assertEqual((root / "observed.json").read_bytes(), observed)
            # No changed root, even if data shape and path are otherwise correct.
            file = root / test.name(6173, "new", "choices")
            file.chmod(0o600)
            file.write_bytes(file.read_bytes() + b"x")
            with self.assertRaises(ValueError):
                test.estimate()
            with self.assertRaises(ValueError):
                test.verify()

    def test_wrong_protocol_and_nonempty_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note"
            path.write_text("owned", encoding="utf-8")
            with self.assertRaises(ValueError):
                run.Study(Path(tmp), True).seal()
            self.assertEqual(path.read_text(), "owned")
        with patch.object(run, "PROTOCOL", "changed"), self.assertRaises(ValueError):
            run.version(True)
