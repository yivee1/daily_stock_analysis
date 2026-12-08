"""Date-split exploratory ranking using observed historical bars, including inactive codes."""
import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

FEATURES = ("momentum20","momentum60","momentum120","log_relative_volume",
            "proximity_to_high","inverse_volatility")
SPEC = dict(version="phase5-ridge-1",cutoff="2026-12-04",training="first 60% of evaluated dates",
            validation="next 20%",test="last 20%",gap_sessions=10,hold_sessions=5,
            score="rank realized SPY-relative return; positive trade net required but no promotion",
            model="Ridge, penalty 0.05, each date equally weighted",
            label="next-session open to fifth-session close minus SPY aligned return",
            cost_bps_per_side=[10,25,50], n=[5,10,20,50], min_trailing_dollar_volume=2_000_000,
            methods=[*FEATURES,"ridge","broad_equal_weight"], historical_prices_already_available=True,
            scope="observed historical bar panel, not a point-in-time type/identity universe; split-adjusted price only")


def write(path, obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")


def date_splits(n, first=120, hold=5, embargo=5):
    available=list(range(first,n-hold,hold))
    if len(available)<10:
        raise ValueError("Insufficient session groups")
    a,b=available[int(len(available)*.6)],available[int(len(available)*.8)]
    return {
        "train":[i for i in available if i+hold<a-embargo],
        "validation":[i for i in available if a<=i and i+hold<b-embargo],
        "test":[i for i in available if i>=b],
    }


def run(database, output, audit=None):
    import numpy as np
    import pandas as pd
    import exchange_calendars as xc

    output.mkdir(parents=True,exist_ok=True)
    write(output/"MODEL_SPEC.json",dict(**SPEC,features=FEATURES))
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        src="massive_grouped_split_adjusted_v1"
        dates=[r[0] for r in db.execute("SELECT session FROM completed_batch WHERE provider=? AND session<=? ORDER BY session",
                                      (src,SPEC["cutoff"]))]
        calendar=xc.get_calendar("XNYS")
        if dates!=[i.date().isoformat() for i in calendar.sessions_in_range(dates[0],dates[-1])]:
            raise ValueError("Expected consecutive XNYS data checkpoints")
        symbols=[r[0] for r in db.execute("SELECT DISTINCT symbol FROM bars WHERE provider=? AND session<=? ORDER BY symbol",
                                        (src,SPEC["cutoff"]))]
        di={d:i for i,d in enumerate(dates)}
        si={s:i for i,s in enumerate(symbols)}
        prices=np.full((6,len(dates),len(symbols)),np.nan,dtype=np.float64)
        for date,symbol,o,h,c,v,amount,low in db.execute(
            "SELECT session,symbol,open,high,close,volume,dollar_volume,low FROM bars WHERE provider=? AND session<=?",
            (src,SPEC["cutoff"])):
            prices[:,di[date],si[symbol]]=(o,h,c,v,np.nan if amount is None else amount,low)
    o,h,c,v,amount,low=prices
    spy=si["SPY"]
    sets=date_splits(len(dates))
    xtx=np.eye(len(FEATURES))*.05
    xty=np.zeros(len(FEATURES))
    blocks={}
    factor=[]
    decay={key:{str(n):[] for n in (1,3,5,10,20,60)} for key in FEATURES}
    dataset=hashlib.sha256()
    for i in [j for indices in sets.values() for j in indices]:
        # Eligibility is fixed at signal close, independent of future quote availability.
        liquid=np.nan_to_num(amount[i-19:i+1],nan=0).mean(axis=0)
        keep=np.isfinite(c[i-120:i+1]).all(axis=0)&(liquid>=SPEC["min_trailing_dollar_volume"])&(c[i]>=2)
        idx=np.flatnonzero(keep)
        current=c[i,idx]
        hist=c[i-20:i+1,idx]
        vol=v[i,idx]/np.maximum(np.mean(v[i-20:i,idx],axis=0),1)
        x=np.column_stack((current/c[i-20,idx]-1,current/c[i-60,idx]-1,current/c[i-120,idx]-1,
                           np.log1p(vol),current/np.max(h[i-20:i,idx],axis=0)-1,
                           -np.std(hist[1:]/hist[:-1]-1,axis=0)))
        ranks=pd.DataFrame(x).rank(pct=True).to_numpy()-.5
        dataset.update(dates[i].encode())
        dataset.update(idx.tobytes()+x.tobytes())
        raw=c[i+5,idx]/o[i+1,idx]-1
        # Missing intermediate sessions also prevent promotion of a seemingly tradable label.
        observed=np.isfinite(c[i+1:i+6,idx]).all(axis=0)&np.isfinite(raw)
        bm=c[i+5,spy]/o[i+1,spy]-1
        y=raw-bm
        blocks[i]=(ranks, raw, observed, bm, idx)
        if i in sets["train"]:
            a,b=ranks[observed],np.clip(y[observed],-.5,.5)
            xtx+=a.T@a/len(b)
            xty+=a.T@(b-b.mean())/len(b)
        row=dict(date=dates[i],eligible=int(keep.sum()),observed_labels=int(observed.sum()))
        for j,key in enumerate(FEATURES):
            values=x[observed,j]
            targets=y[observed]
            def correlation(a,b):
                return float(np.corrcoef(a,b)[0,1]) if np.std(a)>0 and np.std(b)>0 else None
            row[key]=dict(pearson=correlation(values,targets),
                          rank_ic=correlation(pd.Series(values).rank(),pd.Series(targets).rank()))
            if i in sets["test"]:
                order=np.argsort(values,kind="stable")
                chunks=np.array_split(order,5)
                row[key]["realized_excess_quintiles"]=[float(targets[q].mean()) if len(q) else None for q in chunks]
                for horizon in (1,3,5,10,20,60):
                    if i+horizon>=len(dates):
                        continue
                    horizon_return=c[i+horizon,idx]/o[i+1,idx]-1
                    valid=np.isfinite(c[i+1:i+horizon+1,idx]).all(axis=0)&np.isfinite(horizon_return)
                    sample=correlation(pd.Series(x[valid,j]).rank(),pd.Series(horizon_return[valid]).rank())
                    if sample is not None:
                        decay[key][str(horizon)].append(sample)
        factor.append(row)
    coef=np.linalg.solve(xtx,xty)
    comparisons={}
    for partition in ("validation","test"):
        runs={}
        for i in sets[partition]:
            ranks,raw,observed,bm,idx=blocks[i]
            scores={name:ranks[:,n] for n,name in enumerate(FEATURES)}
            scores["ridge"]=ranks@coef
            selectors={f"{name}_top{n}":np.argsort(-score,kind="stable")[:n]
                       for name,score in scores.items() for n in SPEC["n"]}
            selectors["broad_equal_weight"]=np.arange(len(raw))
            runs.setdefault("spy_reset_each_block",[]).append(dict(date=dates[i],missing=0,selected=1,
                stress_gross=float(bm),observable_gross=float(bm),spy_gross=float(bm)))
            if audit is not None:
                for method,selected in {**selectors,"spy_reset_each_block":None}.items():
                    if method not in {"ridge_top20","momentum20_top20","broad_equal_weight","spy_reset_each_block"}:
                        continue
                    indices=idx[selected] if selected is not None else [spy]
                    for asset in indices:
                        path=c[i+1:i+6,asset]
                        opening=o[i+1,asset]
                        visible=bool(np.isfinite(opening) and np.isfinite(path).all())
                        known=path[np.isfinite(path)]
                        mark=float(known[-1]/opening-1) if np.isfinite(opening) and len(known) else None
                        to_num=lambda x:float(x) if np.isfinite(x) else None
                        highs=h[i+1:i+6,asset]
                        lows=low[i+1:i+6,asset]
                        audit(method,dict(partition=partition,symbol=symbols[asset],signal_day=dates[i],entry_day=dates[i+1],
                             exit_day=dates[i+5],entry_open=to_num(opening),exit_close=to_num(path[-1]),
                             visible=visible,mark_only=mark,
                             missing_days=[dates[i+j+1] for j,price in enumerate(path) if not np.isfinite(price)],
                             trailing_20d_dollar_volume=float(np.nan_to_num(amount[i-19:i+1,asset],nan=0).mean()),
                             prior_5d_return=to_num(c[i,asset]/c[i-5,asset]-1),
                             prior_20d_return=to_num(c[i,asset]/c[i-20,asset]-1),
                             close_to_prior_high=to_num(c[i,asset]/np.max(h[i-20:i,asset])-1),
                             mfe=float(np.max(highs)/opening-1) if visible and np.isfinite(highs).all() else None,
                             mae=float(np.min(lows)/opening-1) if visible and np.isfinite(lows).all() else None))
            for method,selected in selectors.items():
                slot=raw[selected]
                clean=observed[selected]
                # A NaN return alone is ambiguous, so all unobservable paths receive the same stress.
                stress=np.where(clean,slot,-1)
                runs.setdefault(method,[]).append(dict(
                    date=dates[i],missing=int((~clean).sum()),selected=len(selected),
                    stress_gross=float(stress.mean()),observable_gross=float(slot[clean].mean()) if clean.any() else None,
                    spy_gross=float(bm)))
        comparisons[partition]={}
        for method,periods in runs.items():
            series=np.array([p["stress_gross"] for p in periods])
            net={str(bp):float(np.prod((1+series)*(1-bp/10000)/(1+bp/10000))-1) for bp in SPEC["cost_bps_per_side"]}
            equity=np.r_[1,np.cumprod((1+series)*.999/1.001)]
            comparisons[partition][method]=dict(periods=periods,net_stress_by_fee_bps=net,
                                                 max_drawdown_10bps=float(np.min(equity/np.maximum.accumulate(equity)-1)))
    meta=dict(spec=SPEC,data_hash=dataset.hexdigest(),database_sessions=len(dates),
              database_symbols=len(symbols),distinct_evaluation_dates=len(blocks),
              splits={k:[dates[i] for i in values] for k,values in sets.items()})
    factors_summary={}
    test_rows=[r for r in factor if r["date"] in meta["splits"]["test"]]
    for key in FEATURES:
        ic=np.array([r[key]["rank_ic"] for r in test_rows if r[key]["rank_ic"] is not None])
        factors_summary[key]=dict(test_mean_rank_ic=float(ic.mean()) if len(ic) else None,
                                  test_icir=float(ic.mean()/ic.std(ddof=1)) if len(ic)>1 and ic.std(ddof=1)>0 else None)
    decay_summary={k:{h:{"dates":len(v),"mean_rank_ic":float(np.mean(v)) if v else None}
                      for h,v in horizons.items()} for k,horizons in decay.items()}
    write(output/"FACTOR_VALIDATION.json",dict(**meta,per_date=factor,factors=factors_summary,rank_ic_decay=decay_summary))
    write(output/"CROSS_SECTIONAL_BACKTEST.json",dict(**meta,books=comparisons,
          missing_policy="full loss stress for unavailable selected paths; observable-only recorded separately",
          position_policy="fresh equal weights per nonoverlapping five-day block; full allocated exposure",admitted=[]))
    write(output/"MODEL_VALIDATION.json",dict(**meta,coefficients=dict(zip(FEATURES,map(float,coef))),
          probability_model=False,blind_test=False,admitted=False,
          limitations=["prior historical research","no point-in-time security type or stable identity",
                       "no verified dividends","short date-cluster sample","execution costs are assumptions"],
          test_metrics={k:v["net_stress_by_fee_bps"] for k,v in comparisons["test"].items()}))
    print({k:len(v) for k,v in sets.items()})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    run(args.database,args.output)
