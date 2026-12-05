"""Clayton version 1 (until 2026-12-05), kept frozen so the tuning test can compare against it.

Not used by any round. See predictors/clayton_stats.py for the current Clayton and
predictors/clayton_tuning.py for the test.
"""
import json
import math

FLAT_BAND = 0.25          # % move counted as "flat"; the same band round.score() uses
TREND_WINDOW = 20         # days in the regression line
MOMENTUM_WINDOW = 5       # days in the momentum average
SHRINK_DAYS = 60          # a mean of n returns is trusted n / (n + SHRINK_DAYS)
MOMENTUM_WEIGHT = 0.25    # the 5-day average is kept at a quarter of its size
MIN_BACKTEST = 10         # fewest replayed days before the method can be trusted at all
MIN_HISTORY = TREND_WINDOW + 1
TRADE_PROBABILITY = 0.55  # below this, abstain


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _sd(xs):
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def daily_returns(closes):
    """Daily log returns in percent."""
    return [math.log(b / a) * 100 for a, b in zip(closes, closes[1:])]


def trend(closes, window=TREND_WINDOW):
    """Least-squares slope of log price over the last `window` closes: (% a day, t-statistic)."""
    ys = [math.log(c) * 100 for c in closes[-window:]]
    n = len(ys)
    if n < 3:
        return 0.0, 0.0
    xs = list(range(n))
    mx, my = _mean(xs), _mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    resid = [y - (my + slope * (x - mx)) for x, y in zip(xs, ys)]
    se = math.sqrt(sum(e * e for e in resid) / (n - 2) / sxx) if n > 2 else 0.0
    return slope, (slope / se if se > 0 else 0.0)


def signals(closes):
    """The three forecasts of tomorrow's % return, each already shrunk for noise."""
    r = daily_returns(closes)
    n = len(r)
    drift = _mean(r) * n / (n + SHRINK_DAYS) if n else 0.0
    recent = r[-MOMENTUM_WINDOW:]
    momentum = _mean(recent) * MOMENTUM_WEIGHT
    slope, t = trend(closes)
    regression = slope * t * t / (t * t + 4)  # a slope with |t| = 2 keeps half its weight
    return {"drift": drift, "momentum": momentum, "regression": regression}


def raw_forecast(closes):
    return _mean(list(signals(closes).values()))


def backtest(closes, min_history=MIN_HISTORY):
    """Walk-forward: forecast each day from the days before it; compare with always predicting 0%."""
    r = daily_returns(closes)
    errs_model, errs_base, hits = [], [], 0
    for i in range(min_history, len(closes)):
        f = raw_forecast(closes[:i])
        actual = r[i - 1]
        errs_model.append(abs(actual - f))
        errs_base.append(abs(actual))
        hits += (f > 0) == (actual > 0)
    days = len(errs_model)
    mae_model, mae_base = _mean(errs_model), _mean(errs_base)
    improvement = (mae_base - mae_model) / mae_base if days and mae_base > 0 else 0.0
    return {"days": days, "mae_model_pct": round(mae_model, 3), "mae_baseline_pct": round(mae_base, 3),
            "improvement": round(improvement, 4), "hit_rate": round(hits / days, 3) if days else None}


def trust(bt):
    """0 (use the no-change baseline) to 1 (use the method in full). 5% lower error earns full trust."""
    if bt["days"] < MIN_BACKTEST:
        return 0.0
    return max(0.0, min(1.0, bt["improvement"] / 0.05))


def band_probabilities(mu, sd):
    sd = max(sd, 0.05)
    up = 1 - _phi((FLAT_BAND - mu) / sd)
    down = _phi((-FLAT_BAND - mu) / sd)
    return {"up": up, "down": down, "flat": max(0.0, 1 - up - down)}


def analyze(closes):
    """Everything Clayton knows about one price series."""
    closes = [float(c) for c in closes]
    r = daily_returns(closes)
    sd = _sd(r)
    sig = signals(closes)
    raw = _mean(list(sig.values()))
    bt = backtest(closes)
    w = trust(bt)
    mu = raw * w
    probs = band_probabilities(mu, sd if sd > 0 else 1.0)
    if mu == 0:
        direction = "flat"
    else:
        direction = max(probs, key=probs.get)
        if (direction == "up" and mu <= 0) or (direction == "down" and mu >= 0):
            direction = "flat"
    sma5 = _mean(closes[-5:])
    sma20 = _mean(closes[-20:])
    slope, t = trend(closes)
    return {
        "days": len(closes), "last_usd": closes[-1], "volatility_pct": round(sd, 3),
        "signals_pct": {k: round(v, 3) for k, v in sig.items()}, "raw_forecast_pct": round(raw, 3),
        "trend_slope_pct": round(slope, 3), "trend_t": round(t, 2),
        "sma5_usd": round(sma5, 2), "sma20_usd": round(sma20, 2),
        "above_sma20_pct": round((closes[-1] / sma20 - 1) * 100, 2) if sma20 else 0.0,
        "return_5d_pct": round((closes[-1] / closes[-6] - 1) * 100, 2) if len(closes) > 5 else None,
        "return_20d_pct": round((closes[-1] / closes[-21] - 1) * 100, 2) if len(closes) > 20 else None,
        "backtest": bt, "trust": round(w, 2), "expected_return_pct": round(mu, 3),
        "probabilities": {k: round(v, 3) for k, v in probs.items()}, "direction": direction,
    }




def v1_action(stats):
    """buy / sell / abstain exactly as version 1 decided."""
    direction, mu = stats["direction"], stats["expected_return_pct"]
    if direction == "up" and mu <= 0 or direction == "down" and mu >= 0:
        direction = "flat"
    p = stats["probabilities"][direction]
    bt = stats["backtest"]
    beats = bt["days"] >= MIN_BACKTEST and bt["improvement"] > 0
    if direction != "flat" and p >= TRADE_PROBABILITY and beats:
        return "buy" if direction == "up" else "sell"
    return "abstain"
