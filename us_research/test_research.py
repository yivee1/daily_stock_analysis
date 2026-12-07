import csv
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from research import research, write_report


class ResearchTest(unittest.TestCase):
    def test_discovers_candidate_and_fills_benchmark_next_session(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            directory, bars = root / "directory.csv", root / "bars.csv"
            dates = [date(2025, 1, 2) + timedelta(days=i) for i in range(24)]
            as_of = dates[22]
            directory.write_text(f"date,symbol,name\n{as_of},NEWX,Fixture company\n{as_of},SPY,Fixture ETF\n")
            with bars.open("w", newline="") as data:
                writer = csv.writer(data)
                writer.writerow("date symbol open high low close volume source".split())
                for index, day in enumerate(dates):
                    writer.writerow([day, "NEWX", 99, 101, 97, 99, 30000 if index >= 22 else 20000, "fixture"])
                    writer.writerow([day, "SPY", 100 + index, 103 + index, 99 + index, 102 + index, 20000, "fixture"])
            result = research(directory, bars, as_of)
            self.assertEqual(result["bars_as_of"], 2)
            self.assertEqual([row["symbol"] for row in result["candidates"]], ["NEWX"])
            self.assertEqual([row["date"] for row in result["backtest"]["trades"]],
                             [day.isoformat() for day in dates[21:23]])
            self.assertAlmostEqual(result["backtest"]["trades"][0]["net_return"],
                                   123 * .999 / (121 * 1.001) - 1)
            write_report(result, root / "reports")
            self.assertEqual(len(list((root / "reports").iterdir())), 3)


if __name__ == "__main__":
    unittest.main()
