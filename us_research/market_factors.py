"""Calendar-gated daily factor and candidate calculations."""
from itertools import groupby
from math import sqrt
from statistics import mean, pstdev

SECTOR_ETFS = {
    "XLC": "通信服务", "XLY": "可选消费", "XLP": "必需消费", "XLE": "能源", "XLF": "金融",
    "XLV": "医疗保健", "XLI": "工业", "XLB": "原材料", "XLRE": "房地产", "XLK": "信息技术", "XLU": "公用事业",
}


def ema(values, window):
    alpha = 2 / (window + 1)
    average = mean(values[:window])
    for value in values[window:]:
        average += alpha * (value - average)
    return average


def directional_indicators(high, low, close, window=14):
    true_ranges = [max(h-l, abs(h-prev), abs(l-prev)) for h,l,prev in zip(high[1:], low[1:], close)]
    rises = [b-a for a,b in zip(high,high[1:])]
    drops = [a-b for a,b in zip(low,low[1:])]
    positive = [a if a>max(0,b) else 0 for a,b in zip(rises,drops)]
    negative = [b if b>max(0,a) else 0 for a,b in zip(rises,drops)]
    differences = []
    atr, up, down = (mean(values[:window]) for values in (true_ranges,positive,negative))
    for i in range(window-1,len(true_ranges)):
        if i >= window:
            atr += (true_ranges[i]-atr)/window
            up += (positive[i]-up)/window
            down += (negative[i]-down)/window
        differences.append(100*abs(up-down)/(up+down) if up+down else 0)
    if len(differences)<window:
        return atr, None
    adx = mean(differences[:window])
    for value in differences[window:]:
        adx += (value-adx)/window
    return atr, adx


def factors(symbol, history):
    """history is a contiguous sequence of completed sessions, ending at analysis date."""
    days, high, low, close, volume, turnover = zip(*history)
    n = len(days)
    current = close[-1]
    average = mean(volume[-21:-1])
    stop = min(low[-6:-1])
    trigger = max(high[-21:-1])
    changes = [b-a for a,b in zip(close,close[1:])]
    u,d = (mean(values[:14]) for values in ([max(0,v) for v in changes], [max(0,-v) for v in changes]))
    for v in changes[14:]:
        u += (max(0,v)-u)/14
        d += (max(0,-v)-d)/14
    atr, adx = directional_indicators(high,low,close)
    returns = [b/a-1 for a,b in zip(close,close[1:])]
    moving = {str(w):mean(close[-w:]) if n>=w else None for w in (20,50,100,200)}
    start_usd = mean(turnover[-21:-1]) if all(x is not None for x in turnover[-21:-1]) else None
    deviation = pstdev(close[-20:])
    return dict(symbol=symbol, close=current, history_sessions=n, date=days[-1],
                return_by_period={str(w): current/close[-w-1]-1 if n>w else None for w in (1,5,20,60,120,250)},
                moving_averages=moving, ema20=ema(close,20), rsi14=100*u/(u+d) if u+d else 50,
                macd=ema(close,12)-ema(close,26) if n>=26 else None, atr14=atr, adx14=adx,
                bollinger_lower=moving["20"]-2*deviation, bollinger_upper=moving["20"]+2*deviation,
                volume_avg20=average, relative_volume=volume[-1]/average if average else None,
                average_turnover20=start_usd, high52w=max(high[-252:]) if n>=252 else None,
                low52w=min(low[-252:]) if n>=252 else None,
                distance_to_prior_high=current/trigger-1, prior_high=trigger, recent_support=stop,
                volatility20=pstdev(returns[-20:])*sqrt(252),
                volatility_ratio_5_to_prior20=pstdev(returns[-5:])/pstdev(returns[-25:-5])
                if len(returns)>=25 and pstdev(returns[-25:-5]) else None)


def scan(db, provider, days, universe):
    allowed = set(days)
    query = db.execute(
        "SELECT symbol,session,high,low,close,volume,dollar_volume "
        "FROM bars WHERE provider=? AND session BETWEEN ? AND ? ORDER BY symbol,session",
        (provider,days[0],days[-1]),
    )
    result = {}
    anomalies = 0
    for symbol, group in groupby(query,key=lambda row:row[0]):
        if symbol not in universe:
            continue
        rows = [row[1:] for row in group if row[1] in allowed]
        for row, previous in zip(rows[1:],rows):
            anomalies += abs(row[3]/previous[3]-1) >= .5
        if not rows or rows[-1][0]!=days[-1]:
            continue
        trailing = []
        for row, day in zip(reversed(rows),reversed(days)):
            if row[0]!=day:
                break
            trailing.append(row)
        if len(trailing)>=21:
            result[symbol]=factors(symbol,trailing[::-1])
    return result, anomalies


def candidate_pools(factors_by_symbol):
    pools = {name:[] for name in ("early_momentum","potential_breakout","volume_anomaly",
                                 "volatility_compression","relative_strength","oversold_watch",
                                 "trend_continuation","short_history_watch","defensive_etf_watch")}
    spy = factors_by_symbol.get("SPY",{}).get("return_by_period",{}).get("20")
    for symbol,row in factors_by_symbol.items():
        rv, distance, usd = row["relative_volume"],row["distance_to_prior_high"],row["average_turnover20"]
        if row["history_sessions"]<250:
            pools["short_history_watch"].append(symbol)
        if symbol in {"XLU","XLP","XLV"}:
            pools["defensive_etf_watch"].append(symbol)
        if usd is None or usd<1_000_000 or rv is None:
            continue
        if -.03<=distance<0 and rv>=1.25:
            pools["early_momentum"].append(symbol)
        if -.02<=distance<0 and row["return_by_period"]["5"]>0:
            pools["potential_breakout"].append(symbol)
        if rv>=2:
            pools["volume_anomaly"].append(symbol)
        if -.05<=distance<0 and row["volatility_ratio_5_to_prior20"] is not None and row["volatility_ratio_5_to_prior20"]<=.55:
            pools["volatility_compression"].append(symbol)
        if spy is not None and row["return_by_period"]["20"]-spy>=.05:
            pools["relative_strength"].append(symbol)
        if row["rsi14"]<30 and row["return_by_period"]["1"]>0:
            pools["oversold_watch"].append(symbol)
        if row["moving_averages"]["50"] is not None and row["close"]>row["moving_averages"]["20"]>row["moving_averages"]["50"]:
            pools["trend_continuation"].append(symbol)
    return pools
