import csv
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from universe import capture, export

NOW = datetime(2025, 2, 3, 23, tzinfo=timezone.utc)
FOOTER = "File Creation Time: 0203202517:00||||\n"
NASDAQ = ("Symbol|Security Name|Market Category|Test Issue|ETF\n"
          "NEWX|New issuer Common Stock|Q|N|N\n"
          "TST|Test issue|Q|Y|N\n"
          "WRNT|Example Warrants|Q|N|N\n" + FOOTER).encode()
OTHER = ("ACT Symbol|Security Name|Exchange|ETF|Test Issue\n"
         "SPY|Example Fund|P|Y|N\n" + FOOTER).encode()


class UniverseTest(unittest.TestCase):
    def test_capture_exports_new_symbols_with_provenance_and_freezes_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            db, output = Path(folder) / "listings.db", Path(folder) / "directory.csv"

            def fetch(name):
                return NASDAQ if name == "nasdaqlisted.txt" else OTHER

            day = capture(db, fetch, NOW)
            capture(db, lambda name: fetch(name).replace(b"NEWX", b"LATE"), NOW)
            self.assertEqual(export(db, day, output), 2)
            with output.open() as data:
                rows = {row["symbol"]: row for row in csv.DictReader(data)}
            self.assertEqual(set(rows), {"NEWX", "SPY"})
            self.assertEqual(rows["SPY"]["kind"], "ETF")
            self.assertTrue(rows["NEWX"]["published_at"].endswith("-05:00"))
            self.assertTrue(rows["NEWX"]["source"].endswith("nasdaqlisted.txt"))
            with closing(sqlite3.connect(db)) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM snapshot").fetchone()[0], 1)

    def test_missing_or_stale_source_does_not_install_partial_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "listings.db"
            with self.assertRaisesRegex(ValueError, "missing directory footer"):
                capture(db, lambda name: NASDAQ if name == "nasdaqlisted.txt" else b"", NOW)
            with self.assertRaisesRegex(ValueError, "timestamp outside"):
                capture(db, lambda _: NASDAQ.replace(b"02032025", b"01032025"), NOW)
            self.assertFalse(db.exists())
