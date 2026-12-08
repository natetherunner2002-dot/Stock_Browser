"""Candidate signals for the signal lab. Each one returns Events decided at a day's close from data up to
that close only. Every candidate here is tested in examples/signal_lab.py; only those that pass the bar
(predictors/signal_lab.py) may be handed to the agents as a live setup.

Families
    earnings   post-earnings drift and earnings gap continuation (needs SEC earnings dates)
    news       analyst upgrades/downgrades and guidance headlines (needs Alpaca headlines)
    price      short-term reversal, 12-1 momentum, 52-week-high breakouts, gap continuation without news
"""
from __future__ import annotations

import re

import numpy as np

from .signal_lab import Event, lag, ret, rolling_max, rolling_mean, rolling_std


def _features(m):
    if getattr(m, "_feat", None) is not None:
        return m._feat
    C, O, V = m.C, m.O, m.V
    r1 = ret(C, 1)
    spy_r1 = m.spy_C / lag(m.spy_C, 1) - 1
    f = {
        "r1": r1,
        "gap": O / lag(C, 1) - 1,
        "vol20": rolling_std(r1, 20),
        "vol60": rolling_std(r1, 60),
        "advol20": lag(rolling_mean(V * C, 20), 1),            # dollar volume, through yesterday
        "vratio": V / lag(rolling_mean(V, 20), 1),               # today's volume vs the last 20 days
        "r5": ret(C, 5),
        "r21": ret(C, 21),
        "mom12_1": lag(C, 21) / lag(C, 252) - 1,
        "hi252": rolling_max(C, 252),
        "sma50": rolling_mean(C, 50),
        "sma200": rolling_mean(C, 200),
        "spy_r1": spy_r1,
        "spy_sma200": rolling_mean(m.spy_C[None, :], 200)[0],
        "spy_sma50": rolling_mean(m.spy_C[None, :], 50)[0],
        "rng_pos": (C - m.L) / np.where(m.H - m.L > 0, m.H - m.L, np.nan),  # where the close sits in the day
    }
    f["abn1"] = (r1 - spy_r1[None, :]) / f["vol60"].clip(1e-4)  # today's move vs the market, in volatilities
    m._feat = f
    return f


def regime_ok(m, t, kind="sma200"):
    f = _features(m)
    ref = f["spy_sma200"] if kind == "sma200" else f["spy_sma50"]
    return bool(np.isfinite(ref[t]) and m.spy_C[t] > ref[t])


def _liquid(f, s, t, min_dollars=20e6):
    return np.isfinite(f["advol20"][s, t]) and f["advol20"][s, t] >= min_dollars


# ------------------------------------------------------------------------------------------- earnings
def _seen(m, sym, r):
    """First day the earnings release was known: the reaction day, or later if the headline came later."""
    return max(r, getattr(m, "earnings_seen", {}).get(sym, {}).get(r, r))


def earnings_drift(m, min_abn=2.0, confirm_close=0.6, side="both", wait=0, regime=None):
    """Post-earnings drift: on the earnings reaction day, a big move versus the market (|abn| >= min_abn
    volatilities) that closes near the day's high (low for a drop) is followed, entering at the next open
    (or `wait` days later)."""
    f = _features(m)
    out = []
    for sym, days in m.earnings.items():
        s = m.si[sym]
        for r in days:
            t = _seen(m, sym, r) + wait
            if t >= len(m.dates) or not _liquid(f, s, r):
                continue
            a, pos = f["abn1"][s, r], f["rng_pos"][s, r]
            if not (np.isfinite(a) and np.isfinite(pos)):
                continue
            if wait:
                # still holding the move after the wait (close above/below the reaction-day close)
                drift = m.C[s, t] / m.C[s, r] - 1
                if not np.isfinite(drift) or drift * np.sign(a) < 0:
                    continue
            if a >= min_abn and pos >= confirm_close and side in ("both", "long"):
                if regime and not regime_ok(m, t, regime):
                    continue
                out.append(Event(t, s, +1, float(a), {"setup": "earnings_drift", "abn": round(float(a), 2)}))
            elif a <= -min_abn and pos <= 1 - confirm_close and side in ("both", "short"):
                out.append(Event(t, s, -1, float(-a), {"setup": "earnings_drift", "abn": round(float(a), 2)}))
    return out


def earnings_gap_go(m, min_gap=0.03, min_vratio=2.0, side="long", regime=None):
    """Earnings gap continuation: gapped up >= min_gap on the reaction day, held the gap (close >= open)
    on heavy volume."""
    f = _features(m)
    out = []
    for sym, days in m.earnings.items():
        s = m.si[sym]
        for r in days:
            d = _seen(m, sym, r)
            if d >= len(m.dates) or not _liquid(f, s, r):
                continue
            g, vr = f["gap"][s, r], f["vratio"][s, r]
            if not (np.isfinite(g) and np.isfinite(vr)) or vr < min_vratio:
                continue
            if side in ("long", "both") and g >= min_gap and m.C[s, r] >= m.O[s, r]:
                if regime and not regime_ok(m, r, regime):
                    continue
                out.append(Event(d, s, +1, float(g / max(f["vol60"][s, r], 1e-4)), {"setup": "earnings_gap", "gap": round(float(g), 4)}))
            if side in ("short", "both") and g <= -min_gap and m.C[s, r] <= m.O[s, r]:
                out.append(Event(d, s, -1, float(-g / max(f["vol60"][s, r], 1e-4)), {"setup": "earnings_gap", "gap": round(float(g), 4)}))
    return out


# ---------------------------------------------------------------------------------------------- news
UPGRADE = re.compile(r"\b(upgrades\b.*\bto\b|raises? (?:price target|pt)\b|initiates? .*\b(?:buy|outperform|overweight)\b)", re.I)
DOWNGRADE = re.compile(r"\b(downgrades\b.*\bto\b|lowers? (?:price target|pt)\b|cuts? (?:price target|pt)\b|initiates? .*\b(?:sell|underperform|underweight)\b)", re.I)
GUIDE_UP = re.compile(r"\b(raises?|boosts?|lifts?) (?:fy|full[- ]year|annual|q\d|quarterly)?\s*(?:\w+ )?(?:guidance|outlook|forecast)\b", re.I)
GUIDE_DOWN = re.compile(r"\b(cuts?|lowers?|reduces?|slashes?) (?:fy|full[- ]year|annual|q\d|quarterly)?\s*(?:\w+ )?(?:guidance|outlook|forecast)\b", re.I)


def news_days(m, news_rows, pattern, max_syms=2):
    """{(stock index, decision day)} for headlines matching pattern, about at most max_syms stocks.
    A headline counts on the first session whose close comes after it (UTC time -> US Eastern)."""
    from .signal_lab import reaction_index
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    hits = {}
    for created, headline, syms in news_rows:
        if not syms or len(syms) > max_syms or not pattern.search(headline):
            continue
        try:
            ts = datetime.fromisoformat(created.replace("Z", "")).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        et = ts.astimezone(ny)
        t = reaction_index(m.dates, et.strftime("%Y-%m-%d"), after_close=et.strftime("%H:%M") >= "16:00")
        if t is None:
            continue
        for sym in syms:
            if sym in m.si:
                hits.setdefault((m.si[sym], t), headline)
    return hits


def news_signal(m, news_rows, kind="upgrade", confirm=True, regime=None, min_abn=0.0):
    """Analyst upgrades (buy) / downgrades (short), guidance raises/cuts. With confirm, the stock must also
    have moved the same way versus the market that day (the headline mattered)."""
    pat, side = {"upgrade": (UPGRADE, +1), "downgrade": (DOWNGRADE, -1),
                 "guide_up": (GUIDE_UP, +1), "guide_down": (GUIDE_DOWN, -1)}[kind]
    f = _features(m)
    out = []
    for (s, t), head in news_days(m, news_rows, pat).items():
        if not _liquid(f, s, t):
            continue
        a = f["abn1"][s, t]
        if not np.isfinite(a):
            continue
        if confirm and a * side < max(min_abn, 0.0001):
            continue
        if side > 0 and regime and not regime_ok(m, t, regime):
            continue
        out.append(Event(t, s, side, float(a * side), {"setup": kind, "headline": head[:120]}))
    return out


# --------------------------------------------------------------------------------------------- price
def reversal(m, lookback=5, pct=0.05, regime="sma200", every=1):
    """Short-term reversal: buy the biggest losers of the last `lookback` days (bottom pct), when the market
    is above its 200-day average."""
    f = _features(m)
    r = ret(m.C, lookback)
    out = []
    for t in range(260, len(m.dates), every):
        if regime and not regime_ok(m, t, regime):
            continue
        col = r[:, t]
        ok = np.isfinite(col) & np.isfinite(f["advol20"][:, t]) & (f["advol20"][:, t] >= 20e6)
        if ok.sum() < 50:
            continue
        cut = np.quantile(col[ok], pct)
        for s in np.nonzero(ok & (col <= cut))[0]:
            out.append(Event(t, int(s), +1, float(-col[s] / max(f["vol60"][s, t], 1e-4)), {"setup": "reversal"}))
    return out


def momentum(m, top=10, every=21, regime="sma200"):
    """12-1 momentum: once a month buy the top stocks by last year's return skipping the last month."""
    f = _features(m)
    out = []
    for t in range(260, len(m.dates), every):
        if regime and not regime_ok(m, t, regime):
            continue
        col = f["mom12_1"][:, t]
        ok = np.isfinite(col) & (f["advol20"][:, t] >= 20e6)
        idx = np.argsort(np.where(ok, -col, np.inf))[:top]
        for s in idx:
            if ok[s]:
                out.append(Event(t, int(s), +1, float(col[s]), {"setup": "momentum"}))
    return out


def breakout(m, min_vratio=1.5, regime="sma200"):
    """New 52-week closing high on above-average volume, stock above its 50-day average."""
    f = _features(m)
    hi_prev = lag(f["hi252"], 1)
    mask = (m.C > hi_prev) & (f["vratio"] >= min_vratio) & (m.C > f["sma50"]) & (f["advol20"] >= 20e6)
    out = []
    for s, t in zip(*np.nonzero(np.nan_to_num(mask, nan=0).astype(bool))):
        if t < 260 or (regime and not regime_ok(m, t, regime)):
            continue
        out.append(Event(int(t), int(s), +1, float(f["vratio"][s, t]), {"setup": "breakout"}))
    return out


def gap_go(m, min_gap=0.04, min_vratio=2.5, regime="sma200"):
    """Any big gap up held into the close on heavy volume (earnings or not)."""
    f = _features(m)
    mask = (f["gap"] >= min_gap) & (m.C >= m.O) & (f["vratio"] >= min_vratio) & (f["advol20"] >= 20e6)
    out = []
    for s, t in zip(*np.nonzero(np.nan_to_num(mask, nan=0).astype(bool))):
        if t < 260 or (regime and not regime_ok(m, t, regime)):
            continue
        out.append(Event(int(t), int(s), +1, float(f["gap"][s, t]), {"setup": "gap_go"}))
    return out


# ------------------------------------------------------------------- earnings dates from the headlines
EPS_LINE = re.compile(r"(?:\b(?:Q[1-4]|FY)\b.*\bEPS\b|\b(?:reports?|posts?|announces?|delivers?)\b.*\b(?:Q[1-4]|quarter|fiscal)\b.*\b(?:results|earnings)\b|\bearnings (?:beat|miss)\b|\b(?:beats?|tops?|misses) .*\b(?:estimates|consensus|expectations|forecasts?)\b)", re.I)
EPS_BEAT = re.compile(r"\b(?:EPS\b[^,]*\bBeats?|beats?|tops?|exceeds?|surpass(?:es)?|strong|record|raises (?:full-year |annual )?(?:guidance|outlook|forecast))\b", re.I)
EPS_MISS = re.compile(r"\b(?:EPS\b[^,]*\bMiss(?:es)?|miss(?:es)?|falls? short|disappointing|weak(?:er)?|lowers (?:full-year |annual )?(?:guidance|outlook|forecast)|cuts (?:guidance|outlook|forecast))\b", re.I)
SALES_BEAT = re.compile(r"\b(?:Sales|Revenue)\b[^,]*\bBeats?\b", re.I)
SALES_MISS = re.compile(r"\b(?:Sales|Revenue)\b[^,]*\bMiss(?:es)?\b", re.I)


def earnings_from_news(m, news_rows):
    """Earnings releases found in Benzinga's results headlines ("XYZ Q3 2025 Adj. EPS $1.10 Beats $1.02
    Estimate, Sales $2.1B Miss $2.2B"), as {sym: {reaction day: {"eps": +1/-1/0, "sales": +1/-1/0}}}.
    Used when SEC dates are not available; also gives the surprise direction."""
    out = {}
    f = _features(m)
    for (s, t0), head in news_days(m, news_rows, EPS_LINE, max_syms=1).items():
        if re.search(r"\b(schedul|to report|to announce|will report|prepares|preview|date for|conference call)", head, re.I):
            continue  # announcements of a coming release, not the release
        w = np.nan_to_num(np.abs(f["abn1"][s, max(0, t0 - 3):t0 + 1]), nan=-1)
        t = max(0, t0 - 3) + int(np.argmax(w)) if w.size else t0
        eps = 1 if EPS_BEAT.search(head) else -1 if EPS_MISS.search(head) else 0
        sales = 1 if SALES_BEAT.search(head) else -1 if SALES_MISS.search(head) else 0
        out.setdefault(m.syms[s], {})[t] = {"eps": eps, "sales": sales, "headline": head[:160], "seen": t0}
    return out


def use_news_earnings(m, news_rows):
    """Set m.earnings from the headlines (reaction days) and keep the surprise flags on m.surprise."""
    found = earnings_from_news(m, news_rows)
    m.earnings = {sym: sorted(d) for sym, d in found.items()}
    m.earnings_seen = {sym: {r: v["seen"] for r, v in d.items()} for sym, d in found.items()}
    m.surprise = found
    return found


def earnings_surprise(m, need="both_beat", min_abn=1.0, confirm_close=0.5, side="long"):
    """Beat-and-raise drift: EPS and sales both beat (or both miss, for shorts), the stock agreed on the
    day (abnormal move >= min_abn volatilities, close in the upper part of the range)."""
    f = _features(m)
    out = []
    for sym, days in getattr(m, "surprise", {}).items():
        s = m.si[sym]
        for r, sp in days.items():
            if r >= len(m.dates) or not _liquid(f, s, r):
                continue
            a, pos = f["abn1"][s, r], f["rng_pos"][s, r]
            if not (np.isfinite(a) and np.isfinite(pos)):
                continue
            beat = sp["eps"] > 0 and (sp["sales"] >= 0 or need == "eps_beat")
            miss = sp["eps"] < 0 and (sp["sales"] <= 0 or need == "eps_beat")
            d = max(r, sp.get("seen", r))  # cannot act before the headline existed
            if side in ("long", "both") and beat and a >= min_abn and pos >= confirm_close:
                out.append(Event(d, s, +1, float(a), {"setup": "earnings_beat", "headline": sp["headline"]}))
            if side in ("short", "both") and miss and a <= -min_abn and pos <= 1 - confirm_close:
                out.append(Event(d, s, -1, float(-a), {"setup": "earnings_miss", "headline": sp["headline"]}))
    return out


# ------------------------------------------------------------------------- the registered candidates
def candidates(m, news_rows=None):
    """The candidate list, fixed BEFORE the holdout is looked at (2026-12-08). Each: (name, family,
    events, Rules kwargs, first_day). News/earnings-headline signals are only scored where headlines exist."""
    out = [
        ("gap-and-go (any big gap held on heavy volume)", "price", gap_go(m, regime=None), {"slots": 20, "hold": 10}, None),
        ("gap-and-go + 12-month momentum above 0 (combo study 2026-12-08)", "price",
         [e for e in gap_go(m, regime=None) if _features(m)["mom12_1"][e.sym, e.t] > 0], {"slots": 10, "hold": 10}, None),
        ("short-term reversal (5-day losers)", "price", reversal(m, regime=None), {"slots": 10, "hold": 5}, None),
        ("12-1 momentum (monthly top 10)", "price", momentum(m), {"slots": 10, "hold": 21}, None),
        ("52-week-high breakout", "price", breakout(m), {"slots": 10, "hold": 20}, None),
    ]
    if news_rows:
        first = news_rows[0][0][:10]
        use_news_earnings(m, news_rows)
        out += [
            ("earnings beat (EPS + sales) and the stock agreed", "earnings", earnings_surprise(m), {"slots": 20, "hold": 20}, first),
            ("earnings miss (EPS + sales), short", "earnings", earnings_surprise(m, side="short"), {"slots": 20, "hold": 10}, first),
            ("post-earnings drift (big move vs market, both sides)", "earnings", earnings_drift(m), {"slots": 20, "hold": 20}, first),
            ("earnings gap continuation", "earnings", earnings_gap_go(m), {"slots": 20, "hold": 10}, first),
            ("analyst upgrade, stock agreed", "news", news_signal(m, news_rows, "upgrade"), {"slots": 20, "hold": 10}, first),
            ("analyst downgrade, stock agreed (short)", "news", news_signal(m, news_rows, "downgrade"), {"slots": 20, "hold": 10}, first),
            ("guidance raised, stock agreed", "news", news_signal(m, news_rows, "guide_up"), {"slots": 20, "hold": 20}, first),
            ("guidance cut, stock agreed (short)", "news", news_signal(m, news_rows, "guide_down"), {"slots": 20, "hold": 10}, first),
        ]
    return out


# --------------------------------------------------------------------------------------------- shorts
def bear_ok(m, t):
    """SPY closed below its 200-day average (a down-trending market)."""
    f = _features(m)
    return bool(np.isfinite(f["spy_sma200"][t]) and m.spy_C[t] < f["spy_sma200"][t])


def gap_down(m, min_gap=0.04, min_vratio=2.5, bear=False):
    """Short a big gap down that stayed down into the close (close <= open) on heavy volume."""
    f = _features(m)
    mask = (f["gap"] <= -min_gap) & (m.C <= m.O) & (f["vratio"] >= min_vratio) & (f["advol20"] >= 20e6)
    out = []
    for s, t in zip(*np.nonzero(np.nan_to_num(mask, nan=0).astype(bool))):
        if t < 260 or (bear and not bear_ok(m, t)):
            continue
        out.append(Event(int(t), int(s), -1, float(-f["gap"][s, t]), {"setup": "gap_down"}))
    return out


def breakdown(m, min_vratio=1.5, bear=False):
    """Short a new 52-week closing low on above-average volume, below the 50-day average."""
    f = _features(m)
    lo = -rolling_max(-m.C, 252)
    mask = (m.C < lag(lo, 1)) & (f["vratio"] >= min_vratio) & (m.C < f["sma50"]) & (f["advol20"] >= 20e6)
    out = []
    for s, t in zip(*np.nonzero(np.nan_to_num(mask, nan=0).astype(bool))):
        if t < 260 or (bear and not bear_ok(m, t)):
            continue
        out.append(Event(int(t), int(s), -1, float(f["vratio"][s, t]), {"setup": "breakdown"}))
    return out


def fade_runup(m, lookback=5, pct=0.05, bear=False):
    """Short the biggest gainers of the last `lookback` days (top pct), expecting a pullback."""
    f = _features(m)
    r = ret(m.C, lookback)
    out = []
    for t in range(260, len(m.dates)):
        if bear and not bear_ok(m, t):
            continue
        col = r[:, t]
        ok = np.isfinite(col) & (np.nan_to_num(f["advol20"][:, t]) >= 20e6)
        if ok.sum() < 50:
            continue
        cut = np.quantile(col[ok], 1 - pct)
        for s in np.nonzero(ok & (col >= cut))[0]:
            out.append(Event(t, int(s), -1, float(col[s] / max(f["vol60"][s, t], 1e-4)), {"setup": "fade_runup"}))
    return out


def momentum_losers(m, bottom=10, every=21, bear=False):
    """Once a month short the weakest stocks by last year's return skipping the last month."""
    f = _features(m)
    out = []
    for t in range(260, len(m.dates), every):
        if bear and not bear_ok(m, t):
            continue
        col = f["mom12_1"][:, t]
        ok = np.isfinite(col) & (np.nan_to_num(f["advol20"][:, t]) >= 20e6)
        idx = np.argsort(np.where(ok, col, np.inf))[:bottom]
        for s in idx:
            if ok[s]:
                out.append(Event(t, int(s), -1, float(-col[s]), {"setup": "momentum_losers"}))
    return out
