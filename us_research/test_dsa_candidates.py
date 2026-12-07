import unittest
from datetime import date

from dsa_candidates import command


class CandidateBridgeTest(unittest.TestCase):
    def test_limits_and_deduplicates_current_session_candidates(self):
        report = {"date": "2025-02-03", "candidates": [
            {"symbol": value} for value in ("NEWX", "NEWX", "--unsafe", "SPY", "ABC")
        ]}
        self.assertEqual(
            command(report, date(2025, 2, 3), 2)[1:],
            ["main.py", "--stocks", "NEWX,SPY", "--no-notify", "--dry-run"],
        )
        with self.assertRaisesRegex(ValueError, "New York session"):
            command(report, date(2025, 2, 4), 2)
