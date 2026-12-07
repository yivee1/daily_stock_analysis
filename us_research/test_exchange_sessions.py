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
