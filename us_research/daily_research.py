"""Private daily report, continuity audit and immutable shadow observations."""
import argparse
import csv
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from itertools import groupby
from pathlib import Path
from statistics import mean, median

from daily_store import sessions
from market_factors import SECTOR_ETFS, candidate_pools, scan
from massive_daily import PROVIDER

HORIZONS = (20,60,120,200,250,500,750,1250)
FORWARD = (1,3,5,10,20)


def dump(path, document):
    data = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)+"\n"
    scratch = path.with_suffix(".tmp")
    scratch.write_text(data, encoding="utf-8")
    scratch.replace(path)


def history_coverage(db, dates, universe):
    total = Counter()
    trailing = Counter()
    last_symbols = set()
    missing_days = set(dates)
    receipts = []
    rows = 0
    distinct = 0
    historical_matched = 0
    query = db.execute("SELECT symbol,session FROM bars WHERE provider=? ORDER BY symbol,session", (PROVIDER,))
    for symbol, group in groupby(query,key=lambda row:row[0]):
        days = [r[1] for r in group]
        rows += len(days)
        distinct += 1
        missing_days.difference_update(days)
        if days[-1]==dates[-1]:
            last_symbols.add(symbol)
        if symbol not in universe:
            continue
        historical_matched += 1
        total.update(w for w in HORIZONS if len(days)>=w)
        continuous = 0
        for a,b in zip(reversed(days),reversed(dates)):
            if a!=b:
                break
            continuous += 1
        trailing.update(w for w in HORIZONS if continuous>=w)
    for day,count in db.execute("SELECT session,rows FROM completed_batch WHERE provider=? ORDER BY session",(PROVIDER,)):
        receipts.append(dict(session=day,stored_rows=count))
    unmatched = universe-last_symbols
    extras = last_symbols-universe
    normalized = defaultdict(list)
    for sym in extras:
        normalized[sym.replace(".","").replace("-","").replace("/","")].append(sym)
    tentative = {sym:normalized[sym.replace(".","").replace("-","").replace("/","")]
                 for sym in sorted(unmatched)
                 if normalized[sym.replace(".","").replace("-","").replace("/","")]}
    return dict(universe_size=len(universe),qualified_universe_size=None,latest_bar_date=dates[-1],
                latest_total=len(last_symbols),latest_matched=len(last_symbols & universe),
                latest_match_rate=len(last_symbols & universe)/len(universe),
                latest_extra_symbols=sorted(extras),latest_unmatched_symbols=sorted(unmatched),
                tentative_separator_aliases=tentative,applied_aliases=0,
                stored_rows=rows,distinct_historical_symbols=distinct,historical_symbols_matching_directory=historical_matched,
                requests_committed=len(receipts),history_thresholds={
                    str(w):dict(valid_count=total[w],consecutive_to_latest=trailing[w]) for w in HORIZONS},
                oldest_completed=receipts[0]["session"] if receipts else None,
                latest_completed=receipts[-1]["session"] if receipts else None,
                missing_in_requested_calendar=sorted(missing_days),checkpoints=receipts)


def freeze(directory, report, calendar):
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    dated = datetime.fromisoformat(report["generated_at"]).astimezone(calendar.tz).date().isoformat()
    future = [i.date().isoformat() for i in calendar.sessions_in_range(dated,(date.fromisoformat(dated)+timedelta(days=45)).isoformat())
              if i.date().isoformat()>dated]
    payload = dict(observed_at=report["generated_at"],market_date=report["market_date"],
                   cohort="RESEARCH_ONLY",strategy_sha256=report["strategy_sha256"],
                   candidates=report["candidate_stocks"],event_context=report["upcoming_events"],
                   check_dates={str(n):future[n-1] for n in FORWARD}, reference_session=future[0],
                   future_sessions=future[:max(FORWARD)],
                   virtual_fills=0, real_orders=0)
    location = directory / f'{report["market_date"]}.json'
    try:
        with location.open("x",encoding="utf-8") as file:
            json.dump(payload,file,indent=2,ensure_ascii=False,allow_nan=False)
    except FileExistsError:
        pass
    return location


def outcomes(db, location, calendar=None):
    raw = location.read_bytes()
    observation = json.loads(raw)
    results = {}
    requested = observation["check_dates"]
    reference = observation["reference_session"]
    symbols = list(dict.fromkeys([r["symbol"] for r in observation["candidates"]]+["SPY"]))
    expected = observation.get("future_sessions")
    if expected is None and calendar is not None:
        expected = [d.date().isoformat() for d in calendar.sessions_in_range(reference,max(requested.values()))]
    for symbol in symbols:
        series = {r[0]:r[1:] for r in db.execute(
            "SELECT session,open,high,low,close FROM bars WHERE provider=? AND symbol=? AND session BETWEEN ? AND ?",
            (PROVIDER,symbol,reference,max(requested.values())))}
        measures = {}
        for horizon, day in requested.items():
            observed = [series[session] for session in expected if session<=day and session in series] if expected else []
            if len(observed)!=int(horizon) or day not in series or reference not in series:
                measures[horizon] = None
                continue
            basis = series[reference][0]
            measures[horizon] = dict(price_return=series[day][-1]/basis-1,
                                    max_favorable=max(row[1] for row in observed)/basis-1,
                                    max_adverse=min(row[2] for row in observed)/basis-1)
        results[symbol] = measures
    for symbol in symbols:
        for horizon, value in results[symbol].items():
            if value is not None and results["SPY"][horizon] is not None:
                value["excess_vs_SPY"] = value["price_return"]-results["SPY"][horizon]["price_return"]
    return dict(snapshot_sha256=hashlib.sha256(raw).hexdigest(),observation=observation,returns=results,
                measure="first post-observation open to horizon close; extrema are daily ranges, no fills",
                realized_orders=0)


def main():
    import exchange_calendars as xcals

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database",type=Path)
    parser.add_argument("directory",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--shadow-dir",type=Path)
    args = parser.parse_args()
    calendar=xcals.get_calendar("XNYS")
    now=datetime.now(timezone.utc)
    today=now.astimezone(calendar.tz).date()
    plan_start=today.replace(year=today.year-2,day=28 if today.month==2 and today.day==29 else today.day)
    days=sessions(calendar,now,plan_start.isoformat(),release=time(20,15))
    with args.directory.open(encoding="utf-8",newline="") as stream:
        listings={r["symbol"]:r for r in csv.DictReader(stream)}
    if not listings:
        parser.error("empty directory")
    snapshot_days={r["date"] for r in listings.values()}
    if len(snapshot_days)!=1 or not days[-1]<=next(iter(snapshot_days))<=now.astimezone(calendar.tz).date().isoformat():
        parser.error("directory snapshot is stale or future-dated")
    args.output.mkdir(mode=0o700,parents=True,exist_ok=True)
    with closing(sqlite3.connect(args.database.resolve().as_uri()+"?mode=ro",uri=True,timeout=30)) as db:
        db.execute("BEGIN")
        coverage=history_coverage(db,days,set(listings))
        data, anomalies=scan(db,PROVIDER,days[-252:],set(listings))
        pools=candidate_pools(data)
        spy=data.get("SPY",{}).get("return_by_period",{}).get("20")
        sectors=[
            dict(symbol=symbol,sector=name,return20=data[symbol]["return_by_period"]["20"],
                 excess20=data[symbol]["return_by_period"]["20"]-spy if spy is not None else None)
            for symbol,name in SECTOR_ETFS.items() if symbol in data
        ]
        for name in ("early_momentum","potential_breakout","volume_anomaly","volatility_compression","relative_strength"):
            pools[name].sort(key=lambda s:(-data[s]["relative_volume"],s))
        focus=list(dict.fromkeys(pools["early_momentum"][:4]+pools["potential_breakout"][:3]+pools["volume_anomaly"][:3]))[:10]
        candidates=[]
        for symbol in focus:
            row=data[symbol]
            row.update(name=listings[symbol]["name"],listing_kind=listings[symbol]["kind"],
                       verified_industry=None,status="RESEARCH_ONLY",
                       risk="historical split-adjusted daily data; no real-time execution",
                       matches=[name for name,members in pools.items() if symbol in members])
            candidates.append(row)
        generated=datetime.now(timezone.utc).isoformat()
        code=Path(__file__).with_name("market_factors.py").read_bytes()
        report=dict(report_id=f"stage46-{days[-1]}-{generated}",generated_at=generated,market_date=days[-1],
                    data_source=PROVIDER,data_timestamp=days[-1],timestamp_precision="trading_session",
                    universe_size=len(listings),eligible_universe_size=None,
                    historical_data_coverage=coverage["history_thresholds"],scanned_symbols=len(data),
                    candidate_stocks=candidates,candidate_counts={name:len(members) for name,members in pools.items()},
                    candidate_pools=pools,industry_strength=sectors,
                    industry_strength_kind="sector ETF proxies; stock-level classifications not available",
                    strategy_sha256=hashlib.sha256(code).hexdigest(),strategy_validation_status="RESEARCH_ONLY",
                    upcoming_events=[],data_quality=dict(distribution_adjustment=False,live_quotes=False,
                    days_with_data=coverage["requests_committed"],asof_latest=coverage["latest_completed"]==days[-1]),
                    system_health=dict(ai_calls=0, orders=0,production_timer="unverified"))
        dump(args.output/"HISTORICAL_DATA_COVERAGE.json",coverage)
        dump(args.output/"LATEST_MARKET_RESEARCH.json",report)
        lines=["# 全市场日线研究", "", f"行情日期 {days[-1]}。目录 {len(listings):,} 只，扫描 {len(data):,} 只，"
               f"本地完成 {coverage['requests_committed']} 个交易日。仅研究用途。", "",
               "| 研究池 | 数量 |", "|---|---:|"]
        lines.extend(f"| {name} | {len(pool):,} |" for name,pool in pools.items())
        lines.extend(["","重点观察 "+("、".join(focus) or "无")+"。个股行业、AI、实时行情及可执行价格未验证。"])
        (args.output/"LATEST_MARKET_RESEARCH.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
        table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bar_details'").fetchone()
        detail_counts = db.execute("SELECT count(vwap),count(transaction_count) FROM bar_details WHERE provider=?",
                                   (PROVIDER,)).fetchone() if table else (0,0)
        dump(args.output/"DATABASE_QUALITY_REPORT.json",dict(native_vwap_rows=detail_counts[0],
             native_trade_count_rows=detail_counts[1],database_check=db.execute("PRAGMA quick_check").fetchone()[0],
             bytes=args.database.stat().st_size,flags_large_move_pairs=anomalies,
             anomalies_disposition="flagged for reconciliation; no imputation; exploratory labels only",
             publication_delay_seconds=None, equity_type_counter=dict(Counter(r["kind"] for r in listings.values())),
             official_history_master=False, split_adjustment="Massive split-adjusted",cash_dividends_included=False))
        dump(args.output/"STRATEGY_STATUS.json",dict(phase4_parameters_changed=False,admitted=[],current="RESEARCH_ONLY"))
        if args.shadow_dir and candidates:
            path=freeze(args.shadow_dir,report,calendar)
            observations=[outcomes(db,file,calendar) for file in sorted(path.parent.glob("????-??-??.json"))]
        else:
            observations=[]
        dump(args.output/"SHADOW_RESEARCH_STATUS.json",{"observations":observations,"paper_or_live":False})
    print(json.dumps(dict(rows=coverage["stored_rows"],days=coverage["requests_committed"],
                          matched=coverage["latest_matched"],scanned=len(data),counts=report["candidate_counts"],
                          preview=focus),ensure_ascii=False))


if __name__ == "__main__":
    main()
