"""Daily US research from a dated listing snapshot and licensed OHLCV input."""
import argparse
import csv
import json
import math
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import mean


def research(directory, bars, as_of, cost_bps=10, *, directory_date=None):
    if not math.isfinite(cost_bps) or not 0 <= cost_bps < 10000:
        raise ValueError("cost_bps must be in [0, 10000)")
    with directory.open(encoding="utf-8", newline="") as data:
        universe = {
            row["symbol"]: row["name"] for row in csv.DictReader(data)
            if date.fromisoformat(row["date"]) == (directory_date or as_of)
            and re.fullmatch(r"[A-Z][A-Z0-9.\-]*", row["symbol"])
        }
    if not universe:
        raise ValueError("Missing dated directory snapshot")
    history = defaultdict(dict)
    sources = {}
    with bars.open(encoding="utf-8", newline="") as data:
        for row in csv.DictReader(data):
            day = date.fromisoformat(row["date"])
            symbol = row["symbol"]
            if day > as_of or symbol not in universe:
                continue
            values = tuple(float(row[key]) for key in ("open", "high", "low", "close", "volume"))
            opening, high, low, close, volume = values
            if (not all(map(math.isfinite, values)) or not 0 < low <= min(opening, close)
                    or high < max(opening, close) or volume < 0 or not row["source"].strip()):
                raise ValueError(f"Invalid bar for {symbol} on {day}")
            if day in history[symbol]:
                raise ValueError(f"Duplicate bar for {symbol} on {day}")
            history[symbol][day] = values
            sources[symbol, day] = row["source"]
    candidates = []
    for symbol, rows in history.items():
        ordered = sorted(rows)
        if len(ordered) < 21 or ordered[-1] != as_of:
            continue
        prior = [rows[day] for day in ordered[-21:-1]]
        _, _, _, close, volume = rows[as_of]
        average_volume = mean(bar[4] for bar in prior)
        resistance = max(bar[1] for bar in prior)
        support = min(bar[2] for bar in prior[-5:])
        if average_volume <= 0 or close * average_volume < 1_000_000:
            continue
        relative_volume = volume / average_volume
        if not 0.97 * resistance <= close < resistance or relative_volume < 1.25:
            continue
        risk = resistance - support
        if risk <= 0:
            continue
        candidates.append(dict(symbol=symbol, name=universe[symbol], close=close,
                               relative_volume=round(relative_volume, 2), trigger=resistance,
                               invalidation=support, target=resistance + 2 * risk,
                               source=sources[symbol, as_of], status="实验性观察"))
    candidates.sort(key=lambda row: (-row["relative_volume"], row["symbol"]))
    # Single-symbol smoke benchmark. A signal at close fills at the next open
    # and exits at that session's close. There is no same-bar signal execution.
    benchmark = []
    for day, bar in sorted(history.get("SPY", {}).items()):
        benchmark.append((day, bar[0], bar[3]))
    trades = []
    cost = cost_bps / 10000
    for index in range(20, len(benchmark) - 1):
        if benchmark[index][2] <= mean(bar[2] for bar in benchmark[index - 20:index]):
            continue
        day, opening, close = benchmark[index + 1]
        trades.append(dict(date=day.isoformat(), net_return=close * (1-cost) / (opening * (1+cost)) - 1))
    return dict(date=as_of.isoformat(), directory_date=(directory_date or as_of).isoformat(),
                universe_size=len(universe),
                bars_as_of=sum(as_of in rows for rows in history.values()),
                candidates=candidates,
                backtest=dict(symbol="SPY", strategy="20日均线次日开盘至收盘",
                              status="实验性，非选股策略验证", cost_bps_per_side=cost_bps,
                              trades=trades,
                              net_return=math.prod(1 + row["net_return"] for row in trades) - 1
                              if trades else None))


def write_report(report, output):
    output.mkdir(parents=True, exist_ok=True)
    (output / "research.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ["symbol", "name", "close", "relative_volume", "trigger", "invalidation",
              "target", "source", "status"]
    with (output / "research.csv").open("w", encoding="utf-8", newline="") as data:
        writer = csv.DictWriter(data, fields)
        writer.writeheader()
        writer.writerows(report["candidates"])
    lines = [
        f"# 美股研究观察 · {report['date']}",
        "",
        "账户、实时行情及事件数据未核验。以下价位为日线研究条件。",
        f"目录标的 {report['universe_size']} 只，当日有行情 {report['bars_as_of']} 只。",
        "",
        "| 股票 | 收盘价 | 突破观察 | 失效参考 | 目标参考 |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in report["candidates"]:
        lines.append("| {symbol} | {close:.2f} | {trigger:.2f} | {invalidation:.2f} | {target:.2f} |".format(**row))
    if not report["candidates"]:
        lines.append("\n本次数据中没有满足条件的观察标的。")
    (output / "research.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("bars", type=Path)
    parser.add_argument("as_of", type=date.fromisoformat)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cost-bps", type=float, default=10)
    parser.add_argument("--directory-date", type=date.fromisoformat,
                        help="Live research directory snapshot date, which can differ from the last bar")
    args = parser.parse_args()
    write_report(research(args.directory, args.bars, args.as_of, args.cost_bps,
                          directory_date=args.directory_date), args.output)
