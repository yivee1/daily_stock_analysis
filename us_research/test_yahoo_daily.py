import unittest
from datetime import datetime, timezone

from yahoo_daily import collect


class FakeHistory:
    def iterrows(self):
        quote = dict(Open=10, High=12, Low=9, Close=11, Volume=1000)
        return iter([(datetime(2025, 2, 3), quote), (datetime(2025, 2, 4), quote)])


class DailyFallbackTest(unittest.TestCase):
    def test_marks_delay_unknown_and_ignores_current_session(self):
        calls = []

        def fetch(symbol):
            calls.append(symbol)
            return FakeHistory()

        rows = collect(["BRK.B"], fetch, datetime(2025, 2, 4, 20, tzinfo=timezone.utc))
        self.assertEqual(calls, ["BRK-B"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:2], ("2025-02-03", "BRK.B"))
        self.assertEqual(rows[0][-3:], ("false", "", "unverified_fallback"))
