"""Run Strategy Lab from a private daily-store snapshot."""
import argparse
import csv
import hashlib
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

from .engine import paired_interval, simulate


def load_market(database, provider, start, end, symbol="SPY"):
    import exchange_calendars as xcals

    calendar = xcals.get_calendar("XNYS")
    dates = [day.date().isoformat() for day in calendar.sessions_in_range(start,end)]
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True)) as connection:
        rows = connection.execute(
            "SELECT session,open,high,low,close,volume,adjustment,received FROM bars "
            "WHERE provider=? AND symbol=? AND session BETWEEN ? AND ? ORDER BY session",
            (provider,symbol,start,end),
        ).fetchall()
    if [row[0] for row in rows] != dates:
        raise ValueError(f"{symbol}: observed dates do not match the complete XNYS session sequence")
    adjustment = {row[6] for row in rows}
    if len(adjustment)!=1:
        raise ValueError("Adjustment basis differs within the sample")
    for _,o,h,l,c,v,*_ in rows:
        if not all(math.isfinite(x) for x in (o,h,l,c,v)) or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:
            raise ValueError("OHLCV validation failed")
    digest = hashlib.sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()
    return dates,[row[1:5] for row in rows],dict(rows=len(rows),sha256=digest,adjustment=adjustment.pop(),
                                              receipt_range=[min(row[7] for row in rows),max(row[7] for row in rows)])


def experiment(dates,bars,registry,extra_benchmark=None):
    specs = registry["strategies"]
    chosen = {rule["id"]:rule for rule in specs}
    components = [chosen[name] for name in ("sma20","breakout20_10","reversion20")]
    warmup, reserve, fold_size = [registry[name] for name in ("warmup","test_sessions","fold_sessions")]
    cutoff = len(dates)-reserve
    if cutoff <= warmup or reserve%fold_size:
        raise ValueError("Insufficient history for the registered split")
    cost = sum(registry[key] for key in ("fee_bps","half_spread_bps","slippage_bps"))

    def window(spec,start,end,bps=cost,data=bars):
        return simulate(dates,data,spec,start,end,registry["research_capital"],bps,
                        registry["monthly_system_cost_usd"],components if spec["kind"]=="regime_mix" else ())

    results = {spec["id"]: dict(development=window(spec,warmup,cutoff),
                                out_of_sample=window(spec,cutoff,len(dates)),
                                folds=[window(spec,i,i+fold_size) for i in range(cutoff,len(dates),fold_size)])
               for spec in specs}
    if extra_benchmark:
        results["qqq_buy_hold"] = dict(
            development=window(chosen["buy_hold"],warmup,cutoff,data=extra_benchmark),
            out_of_sample=window(chosen["buy_hold"],cutoff,len(dates),data=extra_benchmark),
            folds=[window(chosen["buy_hold"],i,i+fold_size,data=extra_benchmark)
                   for i in range(cutoff,len(dates),fold_size)])
    benchmark = results["buy_hold"]["out_of_sample"]
    gross = {}
    ranking = []
    for spec in specs:
        name = spec["id"]
        run = results[name]["out_of_sample"]
        stats = run["metrics"]
        gross[name] = window(spec,cutoff,len(dates),bps=0)["metrics"]["net_return"]
        excess = stats["net_return"]-benchmark["metrics"]["net_return"]
        interval = paired_interval([a["net_return"]-b["net_return"] for a,b in zip(run["daily"],benchmark["daily"])])
        is_benchmark = spec["period"]=="benchmark"
        reasons = [] if is_benchmark else ["independent multi-year data, adjustment audit and paper trading pending"]
        if not is_benchmark and (stats["net_return"]<=0 or excess<=0):
            reasons.append("nonpositive net return or SPY excess")
        if not is_benchmark and (interval is None or interval[0]<=0):
            reasons.append("exploratory excess interval includes zero or losses")
        ranking.append(dict(strategy=name,version=spec["version"],net_return=stats["net_return"],
                            spy_excess=excess,max_drawdown=stats["max_drawdown"],sharpe=stats["sharpe"],
                            fills=stats["fills"],round_trips=stats["round_trips"],
                            paired_mean_daily_excess_interval=interval,
                            status="BENCHMARK" if is_benchmark else (
                                "OUT_OF_SAMPLE_FAILED" if stats["net_return"]<=0 or excess<=0 else "RESEARCH"),
                            gate_reasons=reasons))
    ranking.sort(key=lambda x: (x["status"]=="BENCHMARK", -(x["sharpe"] if x["sharpe"] is not None else -math.inf),
                               -x["spy_excess"], x["strategy"]))
    sensitivity = {
        "sma_window": {str(w): window(dict(chosen["sma20"],params={"window":w}),cutoff,len(dates))["metrics"]
                       for w in (15,20,25,30)},
        "cost_bps": {str(fee): {s["id"]:window(s,cutoff,len(dates),bps=fee)["metrics"]["net_return"]
                                for s in specs} for fee in (5,10,20,40)},
    }
    return dict(sample_start=dates[0], sample_end=dates[-1], observations=len(dates),
                rules_frozen_for_run=True, truly_forward_unseen=False, admitted_strategies=[],
                results=results, ranking=ranking, gross_no_execution_cost=gross,sensitivity=sensitivity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database",type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    parser.add_argument("output",type=Path)
    parser.add_argument("--provider",default="nasdaq_sample")
    parser.add_argument("--compare-qqq",action="store_true")
    args = parser.parse_args()
    registry_file = Path(__file__).with_name("registry.yaml")
    registry_bytes = registry_file.read_bytes()
    registry = json.loads(registry_bytes)
    dates,bars,metadata = load_market(args.database,args.provider,args.start,args.end)
    comparison = None
    comparison_meta = None
    if args.compare_qqq:
        _,comparison,comparison_meta = load_market(args.database,args.provider,args.start,args.end,"QQQ")
    report = experiment(dates,bars,registry,comparison)
    report.update(provider=args.provider, symbol="SPY", metadata=metadata, comparison_metadata=comparison_meta,
                  registry=registry, registry_sha256=hashlib.sha256(registry_bytes).hexdigest())
    args.output.mkdir(parents=True,exist_ok=False)
    (args.output/"BACKTEST_RESULTS.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    with (args.output/"STRATEGY_RANKING.csv").open("w",newline="") as stream:
        writer = csv.DictWriter(stream,list(report["ranking"][0]))
        writer.writeheader()
        writer.writerows(report["ranking"])
    print(json.dumps({k:report[k] for k in ("observations","sample_start","sample_end","metadata","ranking")},indent=2))


if __name__ == "__main__":
    main()
