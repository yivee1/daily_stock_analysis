"""Relative cash, buy-and-hold and SMA20 baselines on one contiguous slice."""
import math
from statistics import mean, stdev


def evaluate(sessions, bars, initial=10_000, fee_bps=10):
    if (len(sessions) < 21 or sessions != sorted(set(sessions))
            or not math.isfinite(initial) or initial <= 0
            or not math.isfinite(fee_bps) or not 0 <= fee_bps < 10000):
        raise ValueError("Invalid dates, capital or fees")
    if any(day not in bars for day in sessions):
        raise ValueError("An expected session is missing; do not imply a next-session fill")
    market = [bars[day] for day in sessions]
    if any(not math.isfinite(price) or price <= 0 for bar in market for price in bar):
        raise ValueError("Invalid historical price")
    fee_rate = fee_bps / 10000
    results = {}
    for label in ("cash", "buy_hold", "sma20"):
        cash, shares, fees, trades = initial, 0.0, 0.0, 0
        equity = [initial]
        for i, (opening, close) in enumerate(market[20:], start=20):
            wanted = label == "buy_hold" or (
                label == "sma20" and market[i-1][1] > mean(bar[1] for bar in market[i-20:i]))
            if wanted and not shares:
                notional = cash / (1 + fee_rate)
                fees += cash - notional
                shares, cash = notional / opening, 0.0
                trades += 1
            elif not wanted and shares:
                notional = shares * opening
                fees += notional * fee_rate
                cash, shares = notional * (1 - fee_rate), 0.0
                trades += 1
            if i == len(market)-1 and shares:
                notional = shares * close
                fees += notional * fee_rate
                cash, shares = notional * (1 - fee_rate), 0.0
                trades += 1
            equity.append(cash + shares * close)
        returns = [end / start - 1 for start, end in zip(equity, equity[1:])]
        volatility = stdev(returns) if len(returns) > 1 else 0
        peak, drawdown = initial, 0.0
        for value in equity:
            peak = max(peak, value)
            drawdown = min(drawdown, value / peak - 1)
        results[label] = dict(net_return=equity[-1] / initial - 1, max_drawdown=drawdown,
                              sharpe=mean(returns) / volatility * math.sqrt(252) if volatility else None,
                              fills=trades, total_fees=fees)
    for result in results.values():
        result["excess_vs_buy_hold"] = result["net_return"] - results["buy_hold"]["net_return"]
    return dict(start=sessions[20], end=sessions[-1], initial=initial, fee_bps=fee_bps, strategies=results)
