import unittest
from datetime import datetime, time, timezone

from daily_store import sessions

try:
    import exchange_calendars as xcals
except ImportError:
    xcals = None


@unittest.skipIf(xcals is None, "exchange-calendars is installed in the deployment environment")
class ExchangeSessionTest(unittest.TestCase):
    def test_thanksgiving_early_close_and_eod_release(self):
        cal = xcals.get_calendar("XNYS")
        now = datetime(2026,11,27,18,1,tzinfo=timezone.utc)
        self.assertEqual(sessions(cal,now,"2026-11-25"),["2026-11-25","2026-11-27"])
        self.assertEqual(sessions(cal,now,"2026-11-25",time(20,15)),["2026-11-25"])

    def test_daylight_savings_changes_utc_close(self):
        cal = xcals.get_calendar("XNYS")
        self.assertEqual(sessions(cal,datetime(2026,3,9,20,1,tzinfo=timezone.utc),"2026-03-09"),["2026-03-09"])
        self.assertEqual(sessions(cal,datetime(2026,3,6,20,1,tzinfo=timezone.utc),"2026-03-06"),[])

    def test_candidate_bridge_uses_completed_session_and_rejects_old_report(self):
        from dsa_candidates import command, latest_report_session
        from massive_daily import PROVIDER

        cal = xcals.get_calendar("XNYS")
        now = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
        report = {"provider": PROVIDER, "generated_at": "2026-12-07T14:59:00+00:00",
                  "date": "2026-12-04", "candidates": [{"symbol": "NEWX"}]}
        day = latest_report_session(report, now, cal)
        self.assertEqual(command(report, day, 3)[3], "NEWX")
        with self.assertRaisesRegex(ValueError, "stale"):
            latest_report_session(dict(report, generated_at="2026-12-04T14:59:00+00:00"), now, cal)
        after_release = datetime(2026, 12, 8, 1, 16, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "session"):
            command(report, latest_report_session(report, after_release, cal), 3)
