import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from baselines import evaluate
from daily_store import scan_input, store
from massive_daily import adapt
from research import research


class DailyStoreTest(unittest.TestCase):
    def test_private_history_resume_rejects_revision_and_scans_previous_session(self):
        from daily_store import connect
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            db = connect(base / "db.sqlite")
            days = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(23)]
            bars = [dict(date=day, symbol="NEWX", open=99, high=101, low=97, close=99,
                         volume=35000 if day == days[-2] else 20000,
                         adjustment="unknown", received="2025-02-01T00:00:00+00:00")
                    for day in days[:-1]]
            store(db, "fixture", bars[:-1])
            self.assertEqual(store(db, "fixture", bars[-1:], days[-2]), 1)
            self.assertEqual(store(db, "fixture", bars[-1:], days[-2]), 0)
            with self.assertRaisesRegex(ValueError, "Revision differs"):
                store(db, "fixture", [dict(bars[-1], close=100)])
            directory, archive = base/"directory.csv", base/"bars.csv"
            directory.write_text(f"date,symbol,name\n{days[-1]},NEWX,New equity\n")
            cov = scan_input(db, "fixture", days[:-1], directory, archive)
            self.assertEqual(cov["scan_ready"], 1)
            result = research(directory, archive, date.fromisoformat(days[-2]),
                              directory_date=date.fromisoformat(days[-1]))
            self.assertEqual([row["symbol"] for row in result["candidates"]], ["NEWX"])
            db.execute("DELETE FROM bars WHERE session=?", (days[5],))
            self.assertEqual(scan_input(db,"fixture",days[:-1],directory,archive)["scan_ready"],0)
            db.close()

    def test_grouped_metadata_and_incomplete_response(self):
        fixture = {"status":"OK", "adjusted":True, "resultsCount":1, "results":[
            {"T":"TEST","o":2,"h":3,"l":1,"c":2,"v":5,"vw":2,"t":1738339200000}]}
        self.assertEqual(list(adapt(fixture,"2025-01-31","2025-02-01T00:00:00+00:00"))[0]["dollar_volume"],10)
        with self.assertRaisesRegex(ValueError,"Incomplete"):
            list(adapt(dict(fixture,resultsCount=2),"2025-01-31","2025-02-01T00:00:00+00:00"))

    def test_benchmarks_share_dates_and_missing_day_fails_closed(self):
        days = [(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(23)]
        bars = {day:(100+i,100+i) for i,day in enumerate(days)}
        result = evaluate(days,bars)
        self.assertEqual(result["start"],days[20])
        self.assertEqual(result["strategies"]["cash"]["net_return"],0)
        self.assertEqual(result["strategies"]["buy_hold"]["fills"],2)
        del bars[days[-2]]
        with self.assertRaisesRegex(ValueError,"session is missing"):
            evaluate(days,bars)

    def test_rate_limit_delay_honors_retry_after(self):
        from datetime import datetime, timezone

        from massive_daily import retry_delay

        now = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(retry_delay(1, "40"), 40)
        self.assertEqual(retry_delay(2, "Mon, 07 Dec 2026 00:01:00 GMT", now), 60)
        self.assertEqual(retry_delay(3, "invalid"), 8)

    def test_optional_provider_fields_stay_nullable_without_imputation(self):
        from contextlib import closing
        from daily_store import connect

        fixture={"status":"OK","adjusted":True,"resultsCount":2,"results":[
            {"T":"ONE","o":2,"h":3,"l":1,"c":2,"v":5,"vw":2.1,"n":4,"t":1738339200000},
            {"T":"TWO","o":2,"h":3,"l":1,"c":2,"v":5,"n":3,"t":1738339200000}]}
        with closing(connect(":memory:")) as db:
            store(db,"fixture",adapt(fixture,"2025-01-31","2025-02-01T00:00:00+00:00"))
            self.assertEqual(db.execute("SELECT symbol,vwap,transaction_count FROM bar_details ORDER BY symbol").fetchall(),
                             [("ONE",2.1,4),("TWO",None,3)])

    def test_delayed_grouped_response_requires_publication_cutoff(self):
        fixture={"status":"DELAYED","adjusted":True,"resultsCount":1,"results":[
            {"T":"ONE","o":2,"h":3,"l":1,"c":2,"v":5,"t":1796695200000}]}
        with self.assertRaisesRegex(ValueError,"Incomplete"):
            list(adapt(fixture,"2026-12-07","2026-12-08T01:14:59+00:00"))
        self.assertEqual(len(list(adapt(fixture,"2026-12-07","2026-12-08T01:15:00+00:00"))),1)
