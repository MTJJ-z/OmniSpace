"""Each saved prediction is a stable, scoped record, even after a DB round trip."""

import json
import unittest

from omni import watching


class SavedViews(unittest.TestCase):
    def setUp(self):
        self.s = watching.new_state()

    def do(self, action, **args):
        watching.act(self.s, action, args)

    def read(self):
        return watching.view(self.s)["saved"]

    def test_other_member_never_displaces_a_prediction(self):
        self.do("bookmark")
        original = self.read()
        self.do("focus", member="V")
        for i in range(26):
            self.do("seek", day=0, offset=i)
            self.do("bookmark")
        self.assertEqual(len(self.read()), 24)
        self.do("focus", member="U")
        self.assertEqual(self.read(), original)

    def test_restart_does_not_make_graph_keys_distinct(self):
        self.do("options", model="object_gate")
        self.do("bookmark")
        current = self.read()
        self.s = json.loads(json.dumps(self.s))
        self.do("bookmark")
        self.assertEqual(len(self.read()), len(current))
        self.assertEqual(len(self.read()), 2)

    def test_remembers_sources_not_future_edits_or_unselected_branch(self):
        self.do("seek", day=0, offset=100)
        self.do("edit", vent="off")
        self.do("seek", day=0, offset=5)
        self.do("bookmark")
        current = self.read()
        self.setUp()
        self.do("seek", day=0, offset=5)
        self.do("bookmark")
        self.assertEqual(self.read(), current)
        self.assertNotIn("witness", str(current))
        self.assertNotIn("vent", str(current[0].get("events", [])))

    def test_returning_to_a_model_keeps_only_one_identical_record(self):
        self.do("bookmark")
        self.do("options", model="mean")
        self.do("bookmark")
        self.do("options", model=self.s["cuts"][0]["forecast"]["model"])
        self.do("bookmark")
        self.assertEqual(len(self.read()), 2)

    def test_read_and_options_cannot_mutate_saved_predictions(self):
        self.do("options", model="object_gate", edges=[4])
        self.do("bookmark")
        rows = self.read()
        self.s["edges"].clear()
        rows[-1]["forecast"]["future"]["quiet"].clear()
        self.assertEqual(self.read()[-1]["edges"], [4])
        self.assertIn("on10s", self.read()[-1]["forecast"]["future"]["quiet"])
        self.assertNotIn("_path", str(rows))

    def test_rewind_uses_causal_order(self):
        self.do("seek", day=0, offset=600)
        self.do("bookmark")
        self.do("seek", day=0, offset=0)
        self.do("bookmark")
        self.assertEqual([x["offset"] for x in self.read()], [0])
        self.do("seek", day=0, offset=600)
        self.assertEqual([x["offset"] for x in self.read()], [0, 600])
