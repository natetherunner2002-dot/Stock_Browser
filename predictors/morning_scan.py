"""Morning scan (Nate 2026-12-11): Cameron + Dillon watch ~500 stocks, rank the 10 most bullish for the next
day, and hand them to Matthew and Patrick at 9:00 AM ET. This is the free first cut: plain Python scores every
liquid stock at each close from data up to that close only (headlines: published before that day's close).

Scores (all picked BEFORE any result was seen, 2026-12-11)
    momentum    5-day + 21-day return, ranked across stocks
    strong_day  today's move vs the market (in volatilities) with heavy volume and a close near the high
    trend       12-1 month momentum, above the 50 and 200 day averages
    composite   average rank of strong_day, volume, close position, 12-1 momentum and trend
    news        most headlines in the last 24 hours (Dillon's view), up day only; headlines start 2026-04-29
    news_combo  composite rank plus a news-count rank (the full Cameron + Dillon blend)
    dip         the opposite idea, for comparison: the biggest 5-day losers in an uptrend
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np

from .signal_lab import Event
from .signals import _features

SCORES = ("momentum", "strong_day", "trend", "composite", "news", "news_combo", "dip")


def _rank(x):
    """Cross-sectional percentile rank per day (0..1), NaN stays NaN."""
    out = np.full_like(x, np.nan)
    for t in range(x.shape[1]):
        col = x[:, t]
        ok = np.isfinite(col)
        if ok.sum() < 20:
            continue
        r = col[ok].argsort().argsort().astype(float)
        out[ok, t] = r / (ok.sum() - 1)
    return out


def news_counts(m, news, close_utc_hour=20):
    """(stocks, days) count of headlines in the 24 hours before each day's close. Headlines are UTC; the
    cutoff is 20:00 UTC (the 4 PM ET close in summer, an hour before it in winter), so nothing after the
    close is ever counted. Articles tagging more than 3 tickers are skipped (roundups)."""
    cnt = np.zeros(m.C.shape)
    closes = [datetime.fromisoformat(d) + timedelta(hours=close_utc_hour) for d in m.dates]
    stamps = sorted((datetime.fromisoformat(ts[:19]), syms) for ts, _h, syms in news if len(syms) <= 3)
    j = 0
    times = [s for s, _ in stamps]
    import bisect
    for t, cl in enumerate(closes):
        lo, hi = bisect.bisect_left(times, cl - timedelta(hours=24)), bisect.bisect_left(times, cl)
        for k in range(lo, hi):
            for s in stamps[k][1]:
                i = m.si.get(s)
                if i is not None:
                    cnt[i, t] += 1
    first = datetime.fromisoformat(stamps[0][0].isoformat()) if stamps else None
    return cnt, (first.date().isoformat() if first else None)


def score_matrix(m, kind, news_cnt=None, min_dollars=20e6):
    f = _features(m)
    liquid = np.isfinite(f["advol20"]) & (f["advol20"] >= min_dollars) & np.isfinite(m.C)
    if kind == "momentum":
        s = _rank(f["r5"]) + _rank(f["r21"])
    elif kind == "strong_day":
        s = _rank(f["abn1"]) + _rank(np.log(f["vratio"])) + _rank(f["rng_pos"])
        s = np.where(f["r1"] > 0, s, np.nan)
    elif kind == "trend":
        s = _rank(f["mom12_1"])
        s = np.where((m.C > f["sma50"]) & (f["sma50"] > f["sma200"]), s, np.nan)
    elif kind == "composite":
        trend = ((m.C > f["sma50"]).astype(float) + (f["sma50"] > f["sma200"]).astype(float)) / 2
        s = (_rank(f["abn1"]) + _rank(np.log(f["vratio"])) + _rank(f["rng_pos"]) + _rank(f["mom12_1"])
             + np.where(np.isfinite(f["sma200"]), trend, np.nan))
    elif kind == "news":
        s = np.where((news_cnt > 0) & (f["r1"] > 0), news_cnt + 0.01 * _rank(f["abn1"]), np.nan)
    elif kind == "news_combo":
        s = score_matrix(m, "composite", min_dollars=min_dollars) + 2 * _rank(np.where(news_cnt > 0, news_cnt, np.nan))
    elif kind == "dip":
        s = -f["r5"]
        s = np.where(m.C > f["sma200"], s, np.nan)
    else:
        raise ValueError(kind)
    return np.where(liquid, s, np.nan)


def top_n_events(m, score, n=10, start=0, end=None, setup="scan"):
    """The n best-scored stocks at each close: the morning list handed to Matthew and Patrick."""
    end = score.shape[1] - 1 if end is None else end
    out = []
    for t in range(start, end + 1):
        col = score[:, t]
        ok = np.nonzero(np.isfinite(col))[0]
        if len(ok) == 0:
            continue
        best = ok[np.argsort(-col[ok])[:n]]
        for rank, s in enumerate(best):
            out.append(Event(t, int(s), +1, float(n - rank), {"setup": setup, "rank": rank + 1}))
    return out


def forward_stats(m, events, hold, start, end, slip_bp=5.0):
    """Plain list check, no portfolio: each pick bought at the next open and sold at the close `hold` sessions
    later, versus SPY and the average stock over the same days. Returns per-day averages (one number a day)."""
    slip = slip_bp / 1e4
    by_t = {}
    for e in events:
        if start <= e.t and e.t + hold <= end:
            by_t.setdefault(e.t, []).append(e)
    rows = []
    for t, evs in sorted(by_t.items()):
        a, b = t + 1, t + hold
        with np.errstate(all="ignore"):
            pick = np.array([m.C[e.sym, b] / (m.O[e.sym, a] * (1 + slip)) * (1 - slip) - 1 for e in evs])
            avg = float(np.nanmean(m.C[:, b] / m.O[:, a] - 1))
        spy = m.spy_C[b] / m.spy_O[a] - 1
        pick = pick[np.isfinite(pick)]
        if len(pick):
            rows.append((float(pick.mean()), spy, avg))
    if not rows:
        return None
    r = np.array(rows)
    d_spy, d_avg = r[:, 0] - r[:, 1], r[:, 0] - r[:, 2]
    n = len(r)

    def t_(x):
        # days overlap when hold > 1; shrink the sample to non-overlapping blocks for an honest t
        eff = max(2, n / hold)
        return float(x.mean() / (x.std(ddof=1) / np.sqrt(eff))) if x.std() > 0 else 0.0

    return {"days": n, "pick_pct": r[:, 0].mean() * 100, "spy_pct": r[:, 1].mean() * 100,
            "avg_stock_pct": r[:, 2].mean() * 100, "vs_spy_pct": d_spy.mean() * 100, "vs_spy_t": t_(d_spy),
            "vs_avg_pct": d_avg.mean() * 100, "vs_avg_t": t_(d_avg), "beat_spy_days": float((d_spy > 0).mean() * 100)}
