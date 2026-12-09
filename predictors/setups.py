"""Chart setups the signal lab found an edge in, checked on one stock's daily bars (plain code, free).

Same rules as predictors/signals.py (gap_go, breakout), written for a single stock's bar list so the live
rounds can use them without numpy. Tested on 5 years of 514 stocks, entering at the next open:
  gap-and-go  held 10 sessions: +1.1% per trade vs the average stock (782 trades, t 3.3; holdout +1.1%)
              held 1 session:   about 0%, so these trades are held for HOLD_DAYS
  breakout    held 10 sessions: +0.3% vs the average stock (+0.8% holdout); Patrick's yes picked the better ones
A 5% stop cuts gap-and-go to about 0%; a 15% stop keeps most of it (+0.95%).

bars: [(YYYY-MM-DD, open, high, low, close, volume), ...] oldest first, the last bar is the decision day
(its close is the decision close; the trade is entered at the next open).
"""

GAP_AND_GO, BREAKOUT = "gap_and_go", "breakout"
HOLD_DAYS = 10
MIN_DOLLAR_VOLUME = 20e6   # average daily dollar volume over the 20 sessions before the decision day


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def detect(bars, min_gap=0.04, gap_vratio=2.5, breakout_vratio=1.5):
    """The setup on the last bar, or None: {"name", "why", "hold_days", ...numbers}. Gap-and-go wins when both fire."""
    if len(bars) < 22:
        return None
    _, o, _, _, c, v = bars[-1]
    prev_close = bars[-2][4]
    last20 = bars[-21:-1]
    avg_vol = _mean([b[5] for b in last20])
    dollar_vol = _mean([b[4] * b[5] for b in last20])
    if not (o > 0 and c > 0 and prev_close > 0 and avg_vol > 0) or dollar_vol < MIN_DOLLAR_VOLUME:
        return None
    vratio = v / avg_vol
    gap = o / prev_close - 1
    if gap >= min_gap and c >= o and vratio >= gap_vratio:
        return {"name": GAP_AND_GO, "hold_days": HOLD_DAYS, "gap_pct": round(gap * 100, 2),
                "volume_x": round(vratio, 2),
                "why": (f"gap-and-go: opened {gap * 100:+.1f}% above the prior close, held the gap into the close "
                        f"on {vratio:.1f}x normal volume (tested rule: hold {HOLD_DAYS} sessions)")}
    if len(bars) >= 253:
        high_52w = max(b[4] for b in bars[-253:-1])
        sma50 = _mean([b[4] for b in bars[-50:]])
        if c > high_52w and vratio >= breakout_vratio and c > sma50:
            return {"name": BREAKOUT, "hold_days": HOLD_DAYS, "prior_high": round(high_52w, 2),
                    "volume_x": round(vratio, 2),
                    "why": (f"breakout: closed at a new 52-week high (above ${high_52w:g}) on {vratio:.1f}x normal "
                            f"volume, above its 50-day average (tested rule: hold {HOLD_DAYS} sessions)")}
    return None
