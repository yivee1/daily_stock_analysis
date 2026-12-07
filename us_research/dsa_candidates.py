"""Build a bounded DSA CLI invocation from a fresh, privately stored report."""
import argparse
import json
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def command(report, session_date, limit, analyze=False):
    if report.get("date") != session_date.isoformat():
        raise ValueError("Research report does not match the requested New York session")
    if not 1 <= limit <= 5:
        raise ValueError("DSA candidate limit must be between 1 and 5")
    symbols = list(dict.fromkeys(
        row["symbol"] for row in report["candidates"]
        if re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,13}", row["symbol"])
    ))[:limit]
    if not symbols:
        return []
    args = [sys.executable, "main.py", "--stocks", ",".join(symbols), "--no-notify"]
    return args if analyze else [*args, "--dry-run"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--analyze", action="store_true",
                        help="Enable potentially billable DSA model requests")
    args = parser.parse_args()
    day = datetime.now(ZoneInfo("America/New_York")).date()
    invocation = command(json.loads(args.report.read_text(encoding="utf-8")), day, args.limit, args.analyze)
    if not invocation:
        print("本次报告没有候选股票。")
    elif args.execute:
        subprocess.run(invocation, cwd=Path(__file__).resolve().parents[1], check=True, timeout=300)
    else:
        print(json.dumps(invocation))


if __name__ == "__main__":
    main()
