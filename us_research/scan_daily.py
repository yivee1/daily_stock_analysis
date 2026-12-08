"""Run a private, historical-only US scan against the latest available session."""
import argparse
import csv
import json
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from daily_store import connect, scan_input, sessions
from massive_daily import PROVIDER
from research import research, write_report


def main():
    import exchange_calendars as xcals

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path, help="New, private output directory")
    parser.add_argument("--provider", choices=(PROVIDER, "nasdaq_sample"), default=PROVIDER)
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error("Database must have been provisioned by the selected data adapter")
    now = datetime.now(timezone.utc)
    cal = xcals.get_calendar("XNYS")
    latest_days = sessions(cal, now, (now.date() - timedelta(days=550)).isoformat(),
                           release=time(20, 15) if args.provider == PROVIDER else None)
    with args.directory.open(encoding="utf-8", newline="") as data:
        entry = next(csv.DictReader(data), None)
    if not entry:
        parser.error("Listing snapshot empty")
    snapshot = date.fromisoformat(entry["date"])
    if not date.fromisoformat(latest_days[-1]) <= snapshot <= now.astimezone(cal.tz).date():
        parser.error("Listing snapshot is stale or future-dated")
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    with closing(connect(args.database)) as db:
        quality = scan_input(db,args.provider,latest_days[-250:],args.directory,args.output/"scan-input.csv")
    report = research(args.directory,args.output/"scan-input.csv",date.fromisoformat(latest_days[-1]),
                      directory_date=snapshot)
    report.update(generated_at=now.isoformat(), provider=args.provider)
    quality.update(scanned=report["bars_as_of"], candidates=len(report["candidates"]),
                   as_of=now.isoformat(), real_time_signal_count=0,
                   data_status="coverage_missing" if not report["bars_as_of"] else "historical_daily_only")
    write_report(report,args.output)
    (args.output/"coverage.json").write_text(json.dumps(quality,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(quality,ensure_ascii=False))
    return 0 if report["bars_as_of"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
