"""Keep the manual-order and source-age experiments in the standard regression run."""

import unittest

from tools import bedroom_matrix


class BedroomMatrix(unittest.TestCase):
    def test_expected_outcomes_and_command_counts(self):
        report = bedroom_matrix.run()
        self.assertEqual(
            report["summary"]["groups"],
            {"age": 24, "deadline": 8, "coincident": 96, "closed": 8, "device": 84, "gateway": 42},
        )
        for row in report["cases"]:
            with self.subTest(group=row["group"], case=row["id"]):
                self.assertEqual(row["actual"], row["expected"])
        self.assertFalse(report["summary"]["failures"])
