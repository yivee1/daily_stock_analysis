"""Deterministic close-to-next-open long/cash simulation."""
import math
import random
from statistics import mean, stdev


def target(spec, history, current, components=None):
    kind, p = spec["kind"], spec["params"]
    close = history[-1][3]
    if kind == "cash":
        return 0.0
    if kind == "buy_hold":
        return 1.0
    if kind == "sma":
        return float(close > mean(row[3] for row in history[-p["window"]:]))
    if kind == "breakout":
        if current:
            return float(close >= min(row[2] for row in history[-p["exit"]-1:-1]))
        return float(close > max(row[1] for row in history[-p["entry"]-1:-1]))
    if kind == "reversion":
        window = [row[3] for row in history[-p["window"]:]]
        center, spread = mean(window), stdev(window)
        if current:
            return float(close < center)
        return float(spread > 0 and (close-center)/spread < p["entry_z"])
    if kind == "regime_mix":
        trend, breakout, reversal = components
        if regime(history) == "above_sma50":
            return p["up_trend"] * trend + p["up_breakout"] * breakout
        return p["down_reversion"] * reversal
    raise ValueError(f"Unknown strategy kind: {kind}")


def regime(history):
    return "above_sma50" if history[-1][3] > mean(row[3] for row in history[-50:]) else "at_or_below_sma50"


def metrics(equity, fills, closed, usage, initial, system_cost):
    daily = [b/a-1 for a,b in zip(equity,equity[1:])]
    average = mean(daily)
    sd = stdev(daily) if len(daily)>1 else 0.0
    downside = math.sqrt(mean(min(0,r)**2 for r in daily))
    high, drawdown = initial,0.0
    for value in equity:
        high = max(high,value)
        drawdown = min(drawdown,value/high-1)
    annual = (equity[-1]/initial)**(252/len(daily))-1
    pnls = [row["net_pnl"] for row in closed]
    wins, losses = [x for x in pnls if x>0], [x for x in pnls if x<0]
    return dict(net_return=equity[-1]/initial-1, annualized_return=annual,
                max_drawdown=drawdown, sharpe=average/sd*math.sqrt(252) if sd else None,
                sortino=average/downside*math.sqrt(252) if downside else None,
                calmar=annual/-drawdown if drawdown else None,
                fills=len(fills), round_trips=len(pnls), win_rate=len(wins)/len(pnls) if pnls else None,
                avg_win=mean(wins) if wins else None, avg_loss=mean(losses) if losses else None,
                profit_factor=sum(wins)/-sum(losses) if losses else None,
                expectancy_usd=mean(pnls) if pnls else None,
                mean_holding_sessions=mean(row["holding_sessions"] for row in closed) if closed else None,
                turnover=sum(fill["notional"] for fill in fills)/initial,
                transaction_cost_usd=sum(fill["cost"] for fill in fills),
                mean_exposure=mean(usage), system_cost_usd=system_cost,
                economic_return=(equity[-1]-system_cost)/initial-1)


def simulate(dates, bars, spec, start, end, initial, cost_bps, monthly_cost=0.0, component_specs=()):
    if (not 60 <= start < end <= len(dates) or len(dates)!=len(bars)
            or sorted(set(dates))!=list(dates) or not math.isfinite(initial) or initial<=0
            or not math.isfinite(cost_bps) or not 0<=cost_bps<10000
            or not math.isfinite(monthly_cost) or monthly_cost<0):
        raise ValueError("Invalid simulation window or cost")
    cash, units, desired = initial, 0.0, 0.0
    positions = [0.0]*len(component_specs)
    costs = cost_bps/10000
    equity, fills, closed, usage, states, dates_used = [initial], [], [], [], [], []
    episode, entered = 0.0, None

    def fill(delta, price, idx, clock):
        nonlocal cash, units, episode, entered
        if abs(delta) < 1e-9:
            return
        if entered is None:
            entered, episode = idx, 0.0
        size = abs(delta)*price
        cost = size*costs
        cashflow = -delta*price-cost
        cash += cashflow
        episode += cashflow
        units += delta
        fills.append(dict(date=dates[idx], clock=clock, units=delta, notional=size, cost=cost,
                          reference_price=price,
                          decision_date=dates[idx-1] if clock == "next_open" else None))
        if abs(units)<1e-9:
            units = 0.0
            closed.append(dict(net_pnl=episode, holding_sessions=idx-entered+1))
            entered = None

    for i in range(start,end):
        usable = bars[:i]
        positions = [target(rule,usable,old) for rule,old in zip(component_specs,positions)]
        desired = target(spec,usable,desired,positions)
        if not 0<=desired<=1:
            raise ValueError("Position fraction outside cash-account bounds")
        opening, close = bars[i][0], bars[i][3]
        value = cash+units*opening
        difference = desired*value-units*opening
        # Solve for target fraction of equity after proportional transaction cost.
        divisor = 1 + desired*costs if difference>=0 else 1 - desired*costs
        fill(difference/divisor/opening,opening,i,"next_open")
        marked = cash+units*close
        usage.append(units*close/marked)
        if i==end-1:
            fill(-units,close,i,"scheduled_final_close")
        equity.append(cash+units*close)
        states.append(regime(usable))
        dates_used.append(dates[i])
    returns = [end_value/start_value-1 for start_value,end_value in zip(equity,equity[1:])]
    stats = metrics(equity,fills,closed,usage,initial,monthly_cost*12*(end-start)/252)
    state_summary = {
        state: {"sessions": len(values), "conditional_mean_daily_return": mean(values)}
        for state in sorted(set(states))
        if (values := [r for r,s in zip(returns,states) if s==state])
    }
    return dict(start=dates_used[0], end=dates_used[-1], metrics=stats,
                daily=[dict(date=d,equity=v,net_return=r,regime=s,exposure=u)
                       for d,v,r,s,u in zip(dates_used,equity[1:],returns,states,usage)],
                fills=fills, closed_episodes=closed, regime=state_summary)


def paired_interval(excess, seed=43, block=5, repeats=2000):
    """Circular block bootstrap of mean daily excess; exploratory, no multiplicity adjustment."""
    if len(excess)<2*block:
        return None
    rng = random.Random(seed)
    means = []
    n = len(excess)
    for _ in range(repeats):
        values = [excess[(i+j)%n] for i in (rng.randrange(n) for _ in range(math.ceil(n/block)))
                  for j in range(block)]
        means.append(mean(values[:n]))
    means.sort()
    return [means[int((repeats-1)*q)] for q in (.025,.975)]
