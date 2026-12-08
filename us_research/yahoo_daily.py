"""Optional no-key daily-bar fallback for a bounded subset of the listing snapshot."""
import argparse
import csv
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

FIELDS = ("date", "symbol", "open", "high", "low", "close", "volume", "source",
          "retrieved_at", "session", "is_realtime", "delay_seconds", "quality")


def collect(symbols, download, retrieved_at):
    rows = []
    for symbol in symbols:
        provider_symbol = symbol.replace(".", "-")
        history = download(provider_symbol)
        for timestamp, bar in history.iterrows():
            day = timestamp.date()
            values = [float(bar[field]) for field in ("Open", "High", "Low", "Close", "Volume")]
            if day >= retrieved_at.astimezone(ZoneInfo("America/New_York")).date():
                continue
            if not all(map(math.isfinite, values)):
                continue
            rows.append((day.isoformat(), symbol, *values, "Yahoo Finance via yfinance",
                         retrieved_at.isoformat(), "regular_daily", "false", "", "unverified_fallback"))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, default=25, choices=range(1, 101), metavar="1..100")
    args = parser.parse_args()
    import yfinance
    from yfinance.exceptions import YFRateLimitError

    groups = defaultdict(list)
    with args.directory.open(encoding="utf-8", newline="") as data:
        for row in csv.DictReader(data):
            groups[row["date"]].append(row["symbol"])
    if len(groups) != 1:
        parser.error("Provide exactly one dated directory snapshot")
    symbols = sorted(set(next(iter(groups.values()))))
    selected = sorted(symbols, key=lambda symbol: (symbol != "SPY", symbol))[:args.limit]

    def download(symbol):
        return yfinance.Ticker(symbol).history(period="3mo", interval="1d", prepost=False,
                                               auto_adjust=True, timeout=10)

    try:
        rows = collect(selected, download, datetime.now(timezone.utc))
    except YFRateLimitError:
        parser.exit(1, "Yahoo Finance 限流，本次未发布新行情。请使用已授权数据或稍后重试。\n")
    if not rows:
        raise SystemExit("No completed historical bars received; prior output was not replaced")
    with args.output.open("x", encoding="utf-8", newline="") as data:
        writer = csv.writer(data)
        writer.writerow(FIELDS)
        writer.writerows(rows)
    print(f"{len({row[1] for row in rows})}/{len(symbols)} symbols with bars; requested {len(selected)}")


if __name__ == "__main__":
    main()
