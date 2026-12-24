"""Synthetic time, role, masking and Object parity checks. No training required."""

import unittest
from dataclasses import replace

import numpy as np

from experiments.rooms import families as f
from experiments.rooms import inputs, reference
from omni import room_channels as s


def fixture(n=80):
    rows, _ = f.generate(f.PILOT[0], f.Design.pilot(), "fit")
    return rows.take(np.arange(n))


class Layouts(unittest.TestCase):
    def test_graph_partition_keeps_rooms_and_all_channels(self):
        for layout in range(s.LAYOUTS):
            self.assertEqual(s.clusters(layout, "entity"), tuple((j,) for j in range(s.COUNT)))
            groups = s.clusters(layout, "object")
            self.assertEqual(sorted(j for g in groups for j in g), list(range(s.COUNT)))
            self.assertTrue(all(len({s.ZONES[j] for j in g}) == 1 for g in groups))
            self.assertIn(s.TARGET, groups[0])
            self.assertIn(s.BATH.index("vent"), groups[0])
            self.assertNotIn(s.BATH.index("power"), groups[0])
            self.assertLess(len(groups), s.COUNT)
            for edit in (s.REPLACE, s.MOVE):
                changed = s.current_layout(layout, edit)
                self.assertEqual(s.current_layout(changed, edit), layout)

    def test_addresses_are_not_predictions(self):
        r = fixture(1)
        panel = r.take(np.zeros(s.ADDRESSES, dtype=int))
        for condition in range(len(s.SCENES)):
            rows = replace(
                panel.condition(condition), installation=np.arange(s.ADDRESSES, dtype="uint8")
            )
            _, unsorted = inputs.ordered(rows)
            self.assertGreater(len(np.unique(unsorted[0], axis=0)), 1)
            x = inputs.resolve(rows).encode()
            self.assertTrue((x == x[0]).all())
        for wrong in (-1, s.ADDRESSES, True):
            with self.assertRaises(ValueError):
                s.mapping(wrong)

    def test_move_invalidates_history_but_not_future_fresh_samples(self):
        r = fixture().condition(s.MOVE)
        moved = inputs.resolve(r)
        steady = inputs.resolve(r.condition(s.STEADY))
        delta = np.array(s.affected(s.MOVE))
        same = np.setdiff1d(np.arange(s.COUNT), delta)
        self.assertTrue((moved.state[:, delta, :2] == s.PRIOR).all())
        np.testing.assert_array_equal(moved.encode()[:, same], steady.encode()[:, same])
        for key in ("values", "age", "state"):
            np.testing.assert_array_equal(
                getattr(moved, key)[:, delta, 2:], getattr(steady, key)[:, delta, 2:]
            )
        frozen = inputs.resolve(r, diagnostic_old_map=True)
        self.assertFalse(np.array_equal(frozen.values[:, delta], moved.values[:, delta]))
        np.testing.assert_array_equal(frozen.values[:, same], moved.values[:, same])

    def test_new_device_does_not_accept_a_very_late_first_sample(self):
        r = fixture().condition(s.REPLACE)
        r.quality[0, 0, 2] = s.OK
        r.lag[0, 0, 2] = 1
        r.age[0, 0, 2] = 155  # sample at -305 before the -300s rebind
        x = inputs.resolve(r)
        self.assertEqual(x.state[0, 0, 2], s.PRIOR)
        self.assertEqual(x.values[0, 0, 2], 0)
        lost = inputs.resolve(r.condition(s.LOSS))
        self.assertTrue((lost.state[:, s.affected(s.LOSS), 2:] == s.OFFLINE).all())
        bad = inputs.resolve(r.condition(s.UNBOUND))
        self.assertTrue((bad.state[:, s.affected(s.UNBOUND), 2:] == s.INVALID).all())

    def test_late_payload_cannot_leave_an_age_or_status_hint(self):
        rows = fixture(40)
        rows.age[:] = 7
        rows.lag[:] = 8
        baseline = inputs.resolve(rows).encode()
        rows.quality[:] = s.CONFLICT
        rows.age[:] = 4
        rows.values[:] = np.nan
        np.testing.assert_array_equal(inputs.resolve(rows).encode(), baseline)
        self.assertTrue(np.isfinite(baseline).all())

    def test_hide_all_steps_of_both_heaters_and_meters(self):
        r = fixture()
        x = inputs.resolve(r).encode()
        r.values[:, s.MASKED, :] = 0
        r.age[:, s.MASKED, :] = 0
        r.lag[:, s.MASKED, :] = 0
        r.quality[:, s.MASKED, :] = s.INVALID
        z = inputs.resolve(r).encode()
        self.assertFalse(np.array_equal(inputs.mask(x, False), inputs.mask(z, False)))
        np.testing.assert_array_equal(inputs.mask(x, True), inputs.mask(z, True))
        self.assertFalse(inputs.mask(z, True)[:, s.MASKED].any())

    def test_reference_query_matches_visible_inputs(self):
        r = fixture(23)
        r.edit[:] = np.arange(len(r), dtype="uint8") % len(s.SCENES)
        counts = reference.verify(r)
        self.assertEqual(counts["checks"], len(r) * (s.COUNT - len(reference.LOCAL)) * s.FRAMES)
        self.assertGreater(counts["offline_with_template"], 0)
        self.assertGreater(counts["one_source"], 0)
        self.assertGreaterEqual(counts["aliases"], counts["one_source"])

    def test_corrupt_packets_fail_closed(self):
        r = fixture().condition(s.STEADY)
        r.age[:] = 3
        r.lag[:] = 2
        r.quality[:] = s.OK
        for idx, payload in [(0, 4), (1, np.nan), (4, -12), (6, 105)]:
            r.values[:, idx] = payload
            self.assertTrue((inputs.resolve(r).state[:, idx] == s.INVALID).all())
        r.quality[0, 0, 0] = s.PRIOR
        with self.assertRaises(ValueError):
            inputs.resolve(r)
        with self.assertRaises(ValueError):
            s.frame("vent", np.inf, 1, s.OK)


class Households(unittest.TestCase):
    def test_calendar_and_household_holdouts(self):
        d = f.Design()
        d.check()
        self.assertTrue(set(f.SEEDS).isdisjoint(set(f.PILOT) | {f.GALLERY}))
        self.assertEqual(len(d.days("fit")), 28)
        self.assertFalse(set(d.cohort("valid_new")) & set(d.cohort("test_new")))
        self.assertFalse(set(d.cohort("valid_time")) & set(d.cohort("test_time")))
        for part in f.VALID + f.TEST:
            self.assertGreater(min(d.days(part)) - max(d.days("calibrate")), 2)
        ids = d.cohort("test_time")
        earlier = f.traits(f.PILOT[0], d.cohort("fit"))
        later = f.traits(f.PILOT[0], ids)
        for key in earlier.__dict__:
            np.testing.assert_array_equal(getattr(earlier, key)[ids], getattr(later, key))

    def test_changing_outcomes_does_not_affect_inputs(self):
        args = (f.PILOT[1], f.Design.pilot(), "valid_new")
        r, o = f.generate(*args)
        r2, o2 = f.generate(*args, after=37)
        for key, val in r.arrays().items():
            np.testing.assert_array_equal(val, r2.arrays()[key])
        np.testing.assert_array_equal(o.actual[:, 0], o2.actual[:, 0])
        self.assertTrue((o.actual[:, -2:] != o2.actual[:, -2:]).any())
        self.assertTrue(np.isnan(o.labels()[~o.verified]).all())
        self.assertFalse(np.isnan(o.labels()[o.verified]).any())
        self.assertEqual(set(inputs.resolve(r).arrays()), {"values", "state", "age", "layout"})

    def test_read_at_sample_time_instead_of_backdating(self):
        d = f.Design.pilot()
        seed = f.PILOT[0]
        age = np.zeros((len(d.cohort("fit")) * len(d.days("fit")), s.COUNT, s.FRAMES), dtype=np.uint8)
        now = f.environment(seed, d, "fit", age)
        then = f.environment(seed, d, "fit", np.full_like(age, 120))
        np.testing.assert_array_equal(now.base, then.base)
        np.testing.assert_array_equal(now.values[:, 0, -1], now.base[:, 0])
        self.assertTrue((then.values[:, 0, -1] != then.base[:, 0]).any())
        self.assertTrue(
            (
                then.values[:, s.ROLES.index("playing"), -1]
                != now.values[:, s.ROLES.index("playing"), -1]
            ).any()
        )
        # A single physical frame is consistent regardless of its observation date.
        for panel in (now, then):
            for offset in (0, s.WIDTH):
                heat = panel.values[:, offset]
                watts = panel.values[:, offset + s.BATH.index("power")]
                np.testing.assert_array_equal(heat, watts > 1000)

    def test_whole_home_selection_never_mixes_days(self):
        design = f.Design.pilot()
        r, o = f.generate(f.PILOT[0], design, "calibrate")
        ix = np.flatnonzero(o.home == o.home[-1])
        np.testing.assert_array_equal(o.take(ix).day, design.days("calibrate"))
        paired = inputs.resolve(r.take(ix))
        np.testing.assert_array_equal(inputs.resolve(r).take(ix).encode(), paired.encode())
        y = o.labels().copy()
        o.actual[~o.verified] = 1 - o.actual[~o.verified]
        np.testing.assert_array_equal(y, o.labels())


class Electricity(unittest.TestCase):
    def test_meter_comparison_is_paired_and_typical_is_unchanged(self):
        from experiments.rooms import meter

        d = f.Design.pilot()
        args = (f.PILOT[0], d, "valid_new")
        fixed, baseline, lone = meter.panel(*args, "fixed")
        mixed, target, shared = meter.panel(*args, "mixed")
        shifted, other, stress = meter.panel(*args, "shifted")
        self.assertFalse(lone.any())
        self.assertTrue((stress >= shared).all())
        self.assertGreater(shared.sum(), 0)
        off = shifted.values[:, 0, -1] == 0
        watts = shifted.values[:, s.BATH.index("power"), -1]
        self.assertGreater(watts[off].max(), watts[~off].min())
        for case, labels in ((mixed, target), (shifted, other)):
            for k, v in baseline.arrays().items():
                np.testing.assert_array_equal(v, labels.arrays()[k])
            for k, v in fixed.arrays().items():
                if k != "values":
                    np.testing.assert_array_equal(v, case.arrays()[k])
            delta = (fixed.values != case.values).any(axis=(0, 2))
            self.assertEqual(tuple(np.flatnonzero(delta)), (4, 4 + s.WIDTH))
            self.assertTrue((case.values[:, delta, :] >= 0).all())
            np.testing.assert_array_equal(
                inputs.mask(inputs.resolve(fixed).encode(), True),
                inputs.mask(inputs.resolve(case).encode(), True),
            )
        stats = reference.verify(shifted.take(np.arange(10)))
        self.assertEqual(stats["kilowatt_packets"], 5 * 2 * s.FRAMES)

    def test_meter_profile_persists_across_years(self):
        from experiments.rooms.meter import circuits

        d = f.Design()
        early = circuits(f.PILOT[0], d.cohort("fit"), "mixed")
        ids = d.cohort("test_time")
        late = circuits(f.PILOT[0], ids, "mixed")
        for k in ("watts", "dry", "shared"):
            np.testing.assert_array_equal(getattr(early, k)[ids], getattr(late, k))
        with self.assertRaises(ValueError):
            circuits(f.PILOT[0], ids, "test_truth")
