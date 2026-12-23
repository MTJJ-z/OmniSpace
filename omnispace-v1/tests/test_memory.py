import unittest
from dataclasses import replace

from omni.memory import (
    DAY,
    REPLY_WINDOW,
    WEEK,
    Scope,
    advise,
    answer,
    ask,
    clear_person,
    empty_memory,
    lookup,
    public_memory,
    revoke,
    save,
)


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.mem = empty_memory()
        self.u = Scope("H", "U")
        self.v = Scope("H", "V")
        self.facts = dict(
            playing=True, heating=True, water=False, occupied=False, drying=False, bath_end=200
        )
        self.q = ask(self.mem, self.u, 100, "M2")

    def decide(self, at=800, **fields):
        return advise(self.mem, self.u, at, self.facts, **fields)

    def store(self):
        self.assertTrue(answer(self.mem, self.u, 200, self.q, "remind10", explicit=True)["confirmed"])

    def test_delayed_answer_needs_causal_id_scope_and_save(self):
        for scope in (
            self.v,
            Scope("other", "U"),
            replace(self.u, target="ha/other"),
            replace(self.u, version=2),
            replace(self.u, context="music"),
        ):
            with self.assertRaises(ValueError):
                answer(self.mem, scope, 200, self.q, "remind10", explicit=True)
        for q, time in [("unrelated", 200), (self.q, 99), (self.q, 100 + REPLY_WINDOW)]:
            with self.assertRaises(ValueError):
                answer(self.mem, self.u, time, q, "off", explicit=True)
        self.store()
        self.assertIsNone(lookup(self.mem, self.u, 199))
        self.assertFalse(public_memory(self.mem, self.u, 199)["questions"][0]["answered"])
        self.assertEqual(lookup(self.mem, self.u, 200)["goal"], "off_after_bath")
        self.assertIsNone(lookup(self.mem, self.v, 201))
        with self.assertRaises(ValueError):
            answer(self.mem, self.u, 201, self.q, "keep15", explicit=True)

    def test_silence_undelivered_and_unconfirmed_never_grant(self):
        for delivery in ("not_sent", "failed", "delivered", "read"):
            m = empty_memory()
            q = ask(m, self.u, 1, "M", delivery=delivery)
            self.assertIsNone(lookup(m, self.u, DAY))
            if delivery in ("not_sent", "failed"):
                with self.assertRaises(ValueError):
                    answer(m, self.u, 2, q, "remind10", explicit=True)
            else:
                reply = answer(m, self.u, 2, q, "remind10")
                self.assertFalse(reply["confirmed"])
            self.assertIsNone(lookup(m, self.u, DAY))
        self.assertIsNone(ask(self.mem, Scope("H", "unknown"), 100, "A"))
        with self.assertRaises(ValueError):
            save(self.mem, self.u, 200, "keep15", explicit=False)

    def test_delay_from_bath_not_tv(self):
        self.store()
        self.assertEqual(self.decide(560).choice, "wait")
        self.assertEqual(self.decide(560).due, 800)
        self.assertEqual(self.decide(799).choice, "wait")
        self.assertEqual(self.decide().choice, "suggest")
        for update in (
            dict(water=True),
            dict(heating=False),
            dict(occupied=True),
            dict(occupied=None),
            dict(drying=None),
            dict(drying=True),
            dict(playing=False),
            dict(bath_end=None),
            dict(bath_end=801),
        ):
            self.assertEqual(advise(self.mem, self.u, 800, self.facts | update).choice, "quiet")
        self.assertEqual(self.decide(exception=True).choice, "quiet")
        self.assertEqual(self.decide(previous=True).choice, "quiet")
        self.assertEqual(self.decide().choice, "suggest")
        self.assertEqual(advise(self.mem, self.v, 800, self.facts).choice, "quiet")
        self.assertEqual(advise(self.mem, self.u, 800, self.facts | {"bath_end": 680}).due, 1280)

    def test_late_update_never_reissues_past_suggestion(self):
        answer(self.mem, self.u, 950, self.q, "remind10", explicit=True)
        self.assertEqual(self.decide(1000).choice, "quiet")
        self.assertEqual(self.decide(2000).choice, "quiet")
        self.assertEqual(
            advise(self.mem, self.u, 1800, self.facts | dict(bath_end=1200)).choice, "suggest"
        )

    def test_question_budget_and_no_retry(self):
        self.assertIsNone(ask(self.mem, self.u, 100 + DAY, "M3"))
        self.assertIsNone(ask(self.mem, self.u, 100 + WEEK, "M3"))
        self.assertIsNone(ask(self.mem, self.u, 100 + 3 * WEEK, "M2"))
        self.assertIsNotNone(ask(self.mem, self.u, 100 + 3 * WEEK, "M3"))
        self.assertIsNotNone(ask(self.mem, self.v, 120, "V"))
        self.assertEqual(
            advise(empty_memory(), self.u, 100, self.facts, app_open=True, repeat=4).choice, "clarify"
        )
        self.assertEqual(
            advise(empty_memory(), self.u, 100, self.facts, app_open=True, repeat=4, budget=0).choice,
            "quiet",
        )

    def test_supersede_revoke_clear(self):
        self.store()
        save(self.mem, self.u, 300, "quiet", explicit=True, lifetime=1000)
        self.assertIsNone(lookup(self.mem, self.u, 340)["goal"])
        self.assertEqual(self.decide().choice, "quiet")
        self.assertIsNone(lookup(self.mem, self.u, 1400))
        save(self.mem, self.v, 700, "off", explicit=True)
        revoke(self.mem, self.u, 820)
        self.assertIsNone(lookup(self.mem, self.u, 820))
        self.assertIsNotNone(lookup(self.mem, self.u, 210))
        clear_person(self.mem, "H", "U")
        self.assertIsNone(lookup(self.mem, self.u, 210))
        self.assertEqual(len(self.mem["questions"]), 0)
        self.assertIsNotNone(lookup(self.mem, self.v, 820))

    def test_old_answer_not_allowed_after_change(self):
        for op in (
            lambda: revoke(self.mem, self.u, 110),
            lambda: save(self.mem, self.u, 120, "quiet", explicit=True),
        ):
            op()
            with self.assertRaises(ValueError):
                answer(self.mem, self.u, 200, self.q, "remind10", explicit=True)
