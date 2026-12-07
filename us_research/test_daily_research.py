import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from daily_research import outcomes
from market_factors import factors
from massive_daily import PROVIDER


class DailyResearchTest(unittest.TestCase):
    def test_factor_missing_long_history_and_constant_price(self):
        history=[(str(i),100,100,100,1000,100000) for i in range(21)]
        result=factors("TEST",history)
        self.assertEqual(result["return_by_period"]["20"],0)
        self.assertEqual(result["rsi14"],50)
        self.assertIsNone(result["moving_averages"]["50"])
        self.assertIsNone(result["high52w"])

    def test_shadow_returns_use_future_open_and_require_full_horizon(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"shadow.json"
            path.write_text('{"candidates":[{"symbol":"NEW"}],"reference_session":"2026-12-08",'
                            '"future_sessions":["2026-12-08","2026-12-09","2026-12-10"],'
                            '"check_dates":{"1":"2026-12-08","3":"2026-12-10"}}')
            with closing(sqlite3.connect(":memory:")) as db:
                db.execute("CREATE TABLE bars (provider, symbol, session, open, high, low, close)")
                for t in ("NEW","SPY"):
                    db.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?,?)",[
                        (PROVIDER,t,"2026-12-08",100,115,90,110),
                        (PROVIDER,t,"2026-12-10",100,115,90,110)])
                result=outcomes(db,path)
                self.assertAlmostEqual(result["returns"]["NEW"]["1"]["price_return"],.10)
                self.assertIsNone(result["returns"]["NEW"]["3"])
                self.assertEqual(result["returns"]["NEW"]["1"]["excess_vs_SPY"],0)
