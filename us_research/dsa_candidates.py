"""Build a bounded DSA CLI invocation from a fresh, privately stored report."""
import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from daily_store import sessions
from massive_daily import PROVIDER

NEW_YORK = ZoneInfo("America/New_York")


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


def latest_report_session(report, now, calendar):
    """Legacy reports require today's date. Daily scans carry source and generation time."""
    today = now.astimezone(NEW_YORK).date()
    if "generated_at" not in report:
        return today
    generated = datetime.fromisoformat(report["generated_at"])
    provider = report.get("provider")
    if (generated.utcoffset() is None or generated > now
            or generated.astimezone(NEW_YORK).date() != today
            or provider not in (PROVIDER, "nasdaq_sample")):
        raise ValueError("Research scan is stale, future-dated, or has an unknown provider")
    supported = sessions(calendar, now, (today - timedelta(days=14)).isoformat(),
                         release=time(20, 15) if provider == PROVIDER else None)
    if not supported:
        raise ValueError("No complete session is available")
    return datetime.fromisoformat(supported[-1]).date()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--analyze", action="store_true",
                        help="Enable potentially billable DSA model requests")
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    now = datetime.now(NEW_YORK)
    calendar = None
    if "generated_at" in report:
        import exchange_calendars as xcals

        calendar = xcals.get_calendar("XNYS")
    try:
        day = latest_report_session(report, now, calendar)
        invocation = command(report, day, args.limit, args.analyze)
    except ValueError as exc:
        parser.error(str(exc))
    if not invocation:
        print("本次报告没有候选股票。")
    elif args.execute:
        subprocess.run(invocation, cwd=Path(__file__).resolve().parents[1], check=True, timeout=300)
    else:
        print(json.dumps(invocation))


if __name__ == "__main__":
    main()
