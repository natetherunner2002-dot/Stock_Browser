"""Market regimes: name the kind of market a day is in, using only SPY bars up to that day's close.

Nate, 2026-12-13: "get them familiar with every situation in the market". Every training rep, replay and live
round carries a regime label, so lessons can be counted per situation and the agents are told which kind of
market they are in today and how each setup has done in that kind of market before.

Labels (checked in this order; the first that fits wins)
    crash          SPY fell 7%+ in 5 sessions, or is 15%+ below its 1-year high with 20-day volatility over 30%/yr
    bear           SPY below its 200-day average and the 50-day average falling
    high_vol_chop  not trending (SPY within 3% of its 200-day average, or the 50-day flat) and volatility over 20%/yr
    chop           not trending, volatility 20%/yr or less
    bull_volatile  SPY above a rising 50-day and its 200-day average, volatility over 18%/yr
    bull_calm      SPY above a rising 50-day and its 200-day average, volatility 18%/yr or less
    recovery       anything else (above the 200-day but the 50-day still falling, or the reverse)
No lookahead: the label for day t uses closes 0..t only.
"""
from __future__ import annotations

import numpy as np

LABELS = ["crash", "bear", "high_vol_chop", "chop", "bull_volatile", "bull_calm", "recovery"]

DESCRIBE = {
    "crash": "a crash / panic sell-off (fast, deep drop, very high volatility)",
    "bear": "a bear market (S&P below its 200-day average and still falling)",
    "high_vol_chop": "a choppy, volatile market with no clear trend",
    "chop": "a quiet, sideways market with no clear trend",
    "bull_volatile": "a rising but jumpy bull market",
    "bull_calm": "a calm, steadily rising bull market",
    "recovery": "a turning market (trend changing direction)",
}


def _sma(a, n):
    out = np.full(len(a), np.nan)
    c = np.cumsum(np.insert(a, 0, 0.0))
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def label_series(spy_close):
    """One label per day (None during the first 200 days)."""
    c = np.asarray(spy_close, dtype=float)
    T = len(c)
    sma50, sma200 = _sma(c, 50), _sma(c, 200)
    r1 = np.full(T, np.nan)
    r1[1:] = c[1:] / c[:-1] - 1
    out = [None] * T
    for t in range(200, T):
        vol20 = float(np.nanstd(r1[t - 19:t + 1], ddof=1) * np.sqrt(252))
        r5 = c[t] / c[t - 5] - 1
        hi = c[max(0, t - 251):t + 1].max()
        dd = c[t] / hi - 1
        slope50 = sma50[t] / sma50[t - 10] - 1
        above200 = c[t] > sma200[t]
        near200 = abs(c[t] / sma200[t] - 1) < 0.03
        flat50 = abs(slope50) < 0.005
        if r5 <= -0.07 or (dd <= -0.15 and vol20 > 0.30):
            lab = "crash"
        elif not above200 and slope50 < 0:
            lab = "bear"
        elif near200 or flat50:
            lab = "high_vol_chop" if vol20 > 0.20 else "chop"
        elif above200 and slope50 > 0 and c[t] > sma50[t]:
            lab = "bull_volatile" if vol20 > 0.18 else "bull_calm"
        else:
            lab = "recovery"
        out[t] = lab
    return out


def today(spy_close):
    """(label, plain-English description, numbers) for the last day of spy_close."""
    labs = label_series(spy_close)
    lab = labs[-1]
    if lab is None:
        return None, "unknown (not enough history)", {}
    c = np.asarray(spy_close, dtype=float)
    r1 = c[1:] / c[:-1] - 1
    nums = {"vol20_pct": round(float(np.std(r1[-20:], ddof=1) * np.sqrt(252) * 100), 1),
            "vs_200d_pct": round(float((c[-1] / c[-200:].mean() - 1) * 100), 1),
            "off_1y_high_pct": round(float((c[-1] / c[-252:].max() - 1) * 100), 1)}
    return lab, DESCRIBE[lab], nums


def playbook_note(label, playbook):
    """One short paragraph for the agents' prompts: today's regime and how each setup did in it before.
    playbook: {"by_regime": {label: {setup: {"n", "avg_pct", "excess_pct", "win_pct"}}}} (from regime_study)."""
    if not label:
        return ""
    rows = (playbook or {}).get("by_regime", {}).get(label, {})
    bits = []
    for setup, s in sorted(rows.items(), key=lambda kv: -kv[1].get("excess_pct", 0)):
        if s.get("n", 0) < 20:
            continue
        bits.append(f"{setup} {s['avg_pct']:+.2f}%/trade ({s['excess_pct']:+.2f}% vs the average stock, "
                    f"{s['win_pct']:.0f}% wins, {s['n']} trades)")
    hist = ("; ".join(bits)) if bits else "too few past trades in this kind of market to say"
    return (f"Market regime today: {DESCRIBE.get(label, label)}. In past markets like this (2016-2026), these setups did: "
            f"{hist}. We trade gap_and_go and breakout; the others are for comparison. The history uses today's index "
            f"members, which flatters buying, so 'vs the average stock' is the fairer number. Favor what has made money "
            f"in this kind of market and be much pickier with what has lost money in it.")


PLAYBOOK_FILE = __import__("os").path.join(__import__("os").path.dirname(__file__), "data", "regime_playbook.json")


def load_playbook(path=PLAYBOOK_FILE):
    import json
    import os
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def block_for_data(data, benchmark="SPY", playbook=None, log=print):
    """Today's regime paragraph for the agents' prompts, from live SPY closes ('' if anything fails)."""
    try:
        closes = [c for _, c in (data.daily_closes([benchmark], days=260).get(benchmark) or [])]
        if len(closes) < 201:
            return "", None
        lab, _, nums = today(closes)
        note = playbook_note(lab, playbook if playbook is not None else load_playbook())
        log(f"Market regime: {lab} {nums}")
        return note, lab
    except Exception as e:  # never stop a round for this note
        log(f"Market regime skipped: {e}")
        return "", None


# Setups that lost to the average stock in BOTH halves of 2016-2026 (2016-06..2021-06 and 2021-07..2026-12) in these
# regimes (examples/regime_study.py, checked 2026-12-15): Taylor drops the setup's special treatment there (the
# tested-rule entry and the setup starter); the idea can still pass a normal vote.
#   gap_and_go: crash -23.1% / -2.6% vs avg stock, high_vol_chop -0.9% / -1.3%
#   breakout:   crash -2.2% / -2.6%, bear -0.8% / -0.2%
#   breakdown_short: bear only. Shorting lost most in crashes, where the rebounds are the sharpest.
SETUP_SKIP = {"gap_and_go": {"crash", "high_vol_chop"}, "breakout": {"crash", "bear"},
              "breakdown_short": set(LABELS) - {"bear"}}


def setup_allowed(setup_name, label):
    return label not in SETUP_SKIP.get(setup_name, set())
