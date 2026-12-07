"""Private daily OHLCV database and conservative session coverage checks."""
import csv
import math
import sqlite3
from itertools import groupby
from contextlib import closing
from datetime import date, datetime, timezone


FIELDS = ("open", "high", "low", "close", "volume")


def connect(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS bars (
        provider TEXT, session TEXT, symbol TEXT, open REAL, high REAL, low REAL,
        close REAL, volume REAL, dollar_volume REAL, adjustment TEXT NOT NULL,
        actions TEXT, received TEXT NOT NULL, source_time TEXT, quality TEXT NOT NULL,
        PRIMARY KEY (provider, session, symbol))""")
    db.execute("""CREATE TABLE IF NOT EXISTS completed_batch (
        provider TEXT, session TEXT, rows INTEGER NOT NULL, PRIMARY KEY (provider, session))""")
    db.execute("""CREATE TABLE IF NOT EXISTS bar_details (
        provider TEXT, session TEXT, symbol TEXT, vwap REAL, transaction_count INTEGER,
        PRIMARY KEY (provider, session, symbol))""")
    return db


def store(db, provider, rows, complete_on=None):
    """Validate an entire request before publishing it. Do not mix adjustment policies."""
    batch = []
    details = []
    for row in rows:
        session = date.fromisoformat(row["date"]).isoformat()
        symbol = row["symbol"]
        received = datetime.fromisoformat(row["received"])
        if not symbol or received.utcoffset() is None:
            raise ValueError("Missing symbol or timezone-aware receipt time")
        if complete_on is not None and session != complete_on:
            raise ValueError("Grouped response has a mismatched session")
        prices = tuple(float(row[column]) for column in FIELDS)
        opening, high, low, close, volume = prices
        amount = row.get("dollar_volume")
        if (not all(map(math.isfinite, prices)) or not 0 < low <= min(opening,close)
                or high < max(opening,close) or volume < 0
                or (amount is not None and (not math.isfinite(amount) or amount < 0))):
            raise ValueError(f"Invalid OHLCV or turnover for {symbol} on {session}")
        vwap, trades = row.get("vwap"), row.get("transaction_count")
        if vwap is not None and (not isinstance(vwap,(int,float)) or not math.isfinite(vwap) or vwap<=0):
            raise ValueError("Invalid provider VWAP")
        if trades is not None and (not isinstance(trades,int) or isinstance(trades,bool) or trades<0):
            raise ValueError("Invalid provider transaction count")
        if vwap is not None or trades is not None:
            details.append((provider,session,symbol,vwap,trades))
        batch.append((provider, session, symbol, *prices, amount, row["adjustment"], row.get("actions"),
                      received.isoformat(), row.get("source_time"), "historical_validated"))
    if not batch or len({row[:3] for row in batch}) != len(batch):
        raise ValueError("Empty or duplicate data batch")
    with db:
        if complete_on is not None and db.execute(
            "SELECT 1 FROM completed_batch WHERE provider=? AND session=?", (provider, complete_on)
        ).fetchone():
            return 0
        for row in batch:
            existing = db.execute("SELECT open, high, low, close, volume, dollar_volume, adjustment, actions "
                                  "FROM bars WHERE provider=? AND session=? AND symbol=?", row[:3]).fetchone()
            if existing is not None and existing != row[3:11]:
                raise ValueError(f"Revision differs for {row[2]} on {row[1]}; review in a separate source version")
        db.executemany("INSERT OR IGNORE INTO bars VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", batch)
        db.executemany("INSERT OR IGNORE INTO bar_details VALUES (?, ?, ?, ?, ?)", details)
        if complete_on is not None:
            db.execute("INSERT INTO completed_batch VALUES (?, ?, ?)", (provider, complete_on, len(batch)))
    return len(batch)


def sessions(calendar, now, start, release=None):
    days = []
    for item in calendar.sessions_in_range(start, now.astimezone(calendar.tz).date().isoformat()):
        closed = calendar.session_close(item).to_pydatetime()
        gate = max(closed, datetime.combine(item.date(), release, calendar.tz)) if release else closed
        if gate <= now:
            days.append(item.date().isoformat())
    return days


def scan_input(db, provider, expected, directory, output, minimum=21):
    if minimum < 21 or len(expected) < minimum or expected != sorted(set(expected)):
        raise ValueError("Need ordered unique exchange sessions and at least 21 sessions")
    with directory.open(encoding="utf-8", newline="") as data:
        records = list(csv.DictReader(data))
    dates = {row["date"] for row in records}
    if len(dates) != 1:
        raise ValueError("Provide exactly one dated directory snapshot")
    symbols = {row["symbol"] for row in records}
    if len(symbols) != len(records):
        raise ValueError("Directory contains duplicate symbols")
    allowed = set(expected)
    fully_covered = 0
    valid_latest = 0
    scan_ready = 0
    query = db.execute(
        "SELECT session,symbol,open,high,low,close,volume,adjustment FROM bars "
        "WHERE provider=? AND session BETWEEN ? AND ? ORDER BY symbol,session",
        (provider, expected[0], expected[-1]),
    )
    with output.open("w", encoding="utf-8", newline="") as data:
        writer = csv.writer(data)
        writer.writerow(("date", "symbol", *FIELDS, "source"))
        for symbol, group in groupby(query, key=lambda row: row[1]):
            if symbol not in symbols:
                continue
            rows = [row for row in group if row[0] in allowed]
            if not rows:
                continue
            valid_latest += rows[-1][0] == expected[-1]
            if [row[0] for row in rows] == expected and len({row[-1] for row in rows}) == 1:
                fully_covered += 1
            recent = [row for row in rows if row[0] >= expected[-minimum]]
            if [row[0] for row in recent] == expected[-minimum:] and len({row[-1] for row in recent}) == 1:
                writer.writerows((*row[:-1], provider) for row in recent)
                scan_ready += 1
    return dict(listing_snapshot=len(symbols), target_session=expected[-1], valid_latest=valid_latest, scan_ready=scan_ready,
        target_history_sessions=len(expected), target_history_complete=fully_covered)
