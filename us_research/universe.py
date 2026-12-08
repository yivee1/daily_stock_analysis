"""Capture and preserve public US exchange listing directory snapshots."""
import argparse
import csv
import hashlib
import io
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
DIRECTORY = "https://www.nasdaqtrader.com/dynamic/symdir/"
FEEDS = {"nasdaqlisted.txt": "Symbol", "otherlisted.txt": "ACT Symbol"}
SYMBOL = re.compile(r"[A-Z][A-Z0-9.\-]{0,13}")
EXCLUDED = re.compile(r"\b(warrants?|rights?|units?|preferred|preference|notes?|debentures?)\b", re.I)


def parse(payload, filename, retrieved_at):
    lines = payload.decode("utf-8-sig").splitlines()
    if not lines or not lines[-1].startswith("File Creation Time:"):
        raise ValueError(f"{filename}: missing directory footer")
    stamp = lines.pop().split("|", 1)[0].partition(":")[2].strip()
    created = datetime.strptime(stamp, "%m%d%Y%H:%M").replace(tzinfo=NEW_YORK)
    if not retrieved_at - timedelta(days=7) <= created <= retrieved_at + timedelta(minutes=15):
        raise ValueError(f"{filename}: directory timestamp outside the accepted range")
    reader = csv.DictReader(lines, delimiter="|")
    key = FEEDS[filename]
    exchange_key = "Market Category" if key == "Symbol" else "Exchange"
    required = {key, "ETF", "Test Issue", "Security Name", exchange_key}
    if not required.issubset(reader.fieldnames or ()):
        raise ValueError(f"{filename}: unexpected columns")
    result = {}
    for row in reader:
        symbol = row[key]
        name = row["Security Name"]
        if None in row or any(row[field] is None for field in required):
            raise ValueError(f"{filename}: malformed listing")
        if row["Test Issue"] != "N" or not SYMBOL.fullmatch(symbol) or not name.strip():
            continue
        if row["ETF"] == "Y":
            kind = "ETF"
        elif EXCLUDED.search(name):
            continue
        elif re.search(r"\b(ADR|ADS|American Depositary)\b", name, re.I):
            kind = "ADR"
        else:
            kind = "equity_candidate"
        if symbol in result:
            raise ValueError(f"{filename}: duplicate symbol {symbol}")
        result[symbol] = (name, "NASDAQ" if key == "Symbol" else row[exchange_key], kind)
    if not result:
        raise ValueError(f"{filename}: empty listing directory")
    return created.isoformat(), result


def download(filename):
    with urlopen(DIRECTORY + filename, timeout=20) as response:
        payload = response.read(8_000_001)
    if len(payload) > 8_000_000:
        raise ValueError(f"{filename}: directory exceeds expected size")
    return payload


def capture(database, fetch=download, now=None):
    downloaded = {filename: fetch(filename) for filename in FEEDS}
    retrieved = now or datetime.now(timezone.utc)
    parsed = {name: parse(payload, name, retrieved) for name, payload in downloaded.items()}
    snapshot_date = min(datetime.fromisoformat(stamp).date() for stamp, _ in parsed.values())
    if len({datetime.fromisoformat(stamp).date() for stamp, _ in parsed.values()}) != 1:
        raise ValueError("Directory files have different New York publication dates")
    seen = set()
    listings = []
    for filename, (stamp, entries) in parsed.items():
        for symbol, (name, exchange, kind) in entries.items():
            if symbol in seen:
                raise ValueError(f"Conflicting directory entries for {symbol}")
            seen.add(symbol)
            listings.append((snapshot_date.isoformat(), symbol, name, exchange, kind,
                             DIRECTORY + filename, stamp, retrieved.isoformat()))
    digest = hashlib.sha256(b"".join(hashlib.sha256(data).digest() for data in downloaded.values())).hexdigest()
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE IF NOT EXISTS snapshot (day TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        connection.execute("""CREATE TABLE IF NOT EXISTS listing (
            day TEXT, symbol TEXT, name TEXT, exchange TEXT, kind TEXT,
            source TEXT, published_at TEXT, retrieved_at TEXT, PRIMARY KEY (day, symbol))""")
        insert = connection.execute("INSERT OR IGNORE INTO snapshot VALUES (?, ?)",
                                    (snapshot_date.isoformat(), digest))
        if insert.rowcount:
            connection.executemany("INSERT INTO listing VALUES (?, ?, ?, ?, ?, ?, ?, ?)", listings)
    return snapshot_date.isoformat()


def export(database, day, target):
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        rows = connection.execute(
            "SELECT * FROM listing WHERE day = ? ORDER BY symbol", (day,)
        ).fetchall()
    if not rows:
        raise ValueError(f"No captured snapshot for {day}")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("date", "symbol", "name", "exchange", "kind", "source", "published_at", "retrieved_at"))
    writer.writerows(rows)
    target.write_text(output.getvalue(), encoding="utf-8")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("csv_output", type=Path)
    args = parser.parse_args()
    day = capture(args.database)
    print(f"{day}: {export(args.database, day, args.csv_output)} directory securities")
