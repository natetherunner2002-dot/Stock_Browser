"""All-day market watch: free triggers that decide when the paid agents are worth waking. No orders.

Every run during market hours (the workflow runs it every 15 minutes):
  1. Clayton's scan (free Python): today's price so far for every S&P 500 / Nasdaq-100 stock (one Alpaca
     snapshot call per 100 stocks), compared with that stock's normal daily swing. A move of 3+ normal days'
     swings (and at least 2.5%) is unusual: something is happening and it is worth a look.
  2. Breaking news (free): Dillon's Alpaca/Benzinga feed since the last run. A single-stock headline with a
     big-news word (earnings, guidance, FDA, merger, downgrade, ...) on a stock that is also moving
     (1.5+ normal swings or 1.5%) is a trigger.
  3. Only then the paid agents: Cameron (X on Grok), Patrick (Claude), the debate and the vote, Taylor's
     rules, on the best one or two candidates that have not had a round today, inside a hard daily cap.

Why a move size and not Clayton's buy/sell call? On the last six months of closes (S&P 500 + Nasdaq-100),
the days Clayton's model was most sure a stock would rise were followed by a below-average day
(z >= 0.15: -0.58% next day, 32% up). Big moves have no reliable direction either, but they are where the
next-day swings are largest (about 2.0-2.3% vs 1.7%), so that is where judgment can pay. The paid agents
decide the direction; Clayton still votes with his model.
"""
import math
import re
from datetime import datetime, timedelta, timezone

from .headlines import subject
from .market_data import BENCH_DAYS, HISTORY_DAYS, _ny_offset

# ------------------------------------------------------------------ settings (plain numbers, easy to change)

MOVE_SIGMA = 3.0            # stats trigger: today's move vs the stock's normal daily swing (20-day sd)
MOVE_MIN_PCT = 2.5          #   ...and at least this big in %
NEWS_SIGMA = 1.5            # news trigger: the stock must also be moving this many swings
NEWS_MIN_PCT = 1.5          #   ...or this many %
NEWS_MAX_SYMBOLS = 3        # skip market wraps that tag many tickers (same rule as Dillon)
SPLIT_GUARD_PCT = 2.0       # snapshot's previous close vs the daily bars: bigger gap = split/data glitch, skip
FIRST_SCAN = (9, 45)        # New York time: let the opening auction settle first
LAST_WAKE = (15, 0)         # no new paid rounds after 3 PM (Taylor's paper pilot exits 25 min before close)

# Words that make a headline "big news". Matched case-insensitively on word starts.
BIG_NEWS = [
    "earnings", "results", "revenue", "guidance", "outlook", "forecast", "beat", "beats", "miss", "misses",
    "raises", "cuts", "lowers", "upgrade", "upgrades", "upgraded", "downgrade", "downgrades", "downgraded",
    "price target", "fda", "approval", "approves", "approved", "rejects", "trial", "acquire", "acquires",
    "acquisition", "merger", "merge", "buyout", "takeover", "to buy", "deal", "stake", "activist", "investigation",
    "probe", "charges", "lawsuit", "sues", "sued", "settlement", "recall", "halt", "halts", "halted", "bankruptcy",
    "ceo", "resigns", "steps down", "layoffs", "buyback", "dividend", "offering", "spin-off", "spinoff",
    "contract", "partnership", "tariff", "tariffs", "short seller", "short report", "fraud", "plunges", "soars",
    "surges", "tumbles", "jumps", "sinks",
]
_BIG = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(set(BIG_NEWS), key=len, reverse=True))
                  + r")\b", re.I)


def ny_time(now):
    return now + _ny_offset(now)


def market_window(now, first=FIRST_SCAN, last=LAST_WAKE):
    """'before', 'scan' (paid rounds allowed), 'late' (scan only, no new rounds), 'after' the close,
    or 'weekend'. Holidays are caught separately: no trade today in the snapshot."""
    ny = ny_time(now)
    if ny.weekday() >= 5:
        return "weekend"
    hm = (ny.hour, ny.minute)
    if hm < first:
        return "before"
    if hm < last:
        return "scan"
    if hm < (16, 0):
        return "late"
    return "after"


def daily_sd_pct(closes, n=20):
    """The stock's normal daily swing: standard deviation of the last n daily % moves."""
    r = [(b / a - 1) * 100 for a, b in zip(closes[-n - 1:-1], closes[-n:]) if a > 0]
    if len(r) < 5:
        return None
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1))


def move_of(bars, snap, today):
    """Today's move so far for one stock, or None when the data does not line up (stale, split, halted)."""
    if not bars or not snap or snap.get("day") != today:
        return None
    last_day, last_close = bars[-1]
    if last_day >= today or last_close <= 0 or snap["price_usd"] <= 0:
        return None
    if abs(snap["prev_close_usd"] / last_close - 1) * 100 > SPLIT_GUARD_PCT:
        return None
    sd = daily_sd_pct([c for _, c in bars])
    if not sd:
        return None
    pct = (snap["price_usd"] / last_close - 1) * 100
    return {"move_pct": round(pct, 2), "sd_pct": round(sd, 2), "sigma": round(pct / sd, 2),
            "price_usd": snap["price_usd"], "prev_close_usd": last_close, "at": snap.get("at", ""),
            "rel_volume": round(snap["volume"] / snap["prev_volume"], 2) if snap.get("prev_volume") else None}


# Routine headlines that carry a big-news word but rarely move a stock on their own.
_ROUTINE = re.compile(r"price target|\bPT\b|maintains|reiterates|initiates coverage|stocks? (moving|to watch)|"
                      r"\bmovers\b|options activity|unusual options|whale", re.I)
_RATING = re.compile(r"\b(upgrade[sd]?|downgrade[sd]?)\b", re.I)


def big_news_words(headline):
    """The big-news words in a headline; none for routine analyst notes (price-target tweaks, 'maintains')
    unless the rating itself changed."""
    headline = headline or ""
    if _ROUTINE.search(headline) and not _RATING.search(headline):
        return []
    return sorted({m.group(1).lower().strip() for m in _BIG.finditer(headline)} - {"price target"})


def news_hits(articles, universe):
    """{ticker: [article, ...]} for single-stock headlines with a big-news word (newest first)."""
    uni, out = set(universe), {}
    for a in articles:
        syms = [s for s in (a.get("symbols") or []) if s in uni]
        if not syms or len(a.get("symbols") or []) > NEWS_MAX_SYMBOLS:
            continue
        words = big_news_words(a.get("headline", ""))
        if not words:
            continue
        for s in syms:
            if subject(a.get("headline", ""), s) != "company":
                continue  # the bank rating somebody else, or a different firm tagged with this ticker
            out.setdefault(s, []).append({**a, "_words": words})
    return out


def find_triggers(moves, news=None, move_sigma=MOVE_SIGMA, move_min_pct=MOVE_MIN_PCT,
                  news_sigma=NEWS_SIGMA, news_min_pct=NEWS_MIN_PCT):
    """Candidates worth waking the paid agents for, best first.

    moves: {ticker: move_of(...)}; news: news_hits(...). Each candidate says why it fired, so the towers
    and the records can show it. A stock with both a big move and big news ranks first."""
    news = news or {}
    out = []
    for t, m in moves.items():
        if not m:
            continue
        a = abs(m["sigma"])
        stats = a >= move_sigma and abs(m["move_pct"]) >= move_min_pct
        headlines = news.get(t) or []
        newsy = bool(headlines) and (a >= news_sigma or abs(m["move_pct"]) >= news_min_pct)
        if not (stats or newsy):
            continue
        why = []
        if stats:
            why.append(f"moving {m['move_pct']:+.1f}% today, {a:.1f}x its normal daily swing ({m['sd_pct']:.1f}%)")
        if newsy:
            h = headlines[0]
            why.append(f"breaking news ({', '.join(h['_words'][:3])}): {h.get('headline', '')[:140]}"
                       + ("" if stats else f"; stock {m['move_pct']:+.1f}%"))
        kinds = (["stats"] if stats else []) + (["news"] if newsy else [])
        score = round(a + (3.0 if newsy else 0.0) + (1.0 if stats and newsy else 0.0), 2)
        out.append({"ticker": t, "kinds": kinds, "score": score, "why": "; ".join(why), "move": m,
                    "headlines": [{"headline": h.get("headline", ""), "url": h.get("url", ""),
                                   "created_at": h.get("created_at", ""), "words": h["_words"]}
                                  for h in headlines[:3]]})
    out.sort(key=lambda c: -c["score"])
    return out


def intraday_case(ticker, bars, move, bench_bars, spy_price, today, history=HISTORY_DAYS):
    """A live case where 'the last close' is today's price so far, so Clayton, Taylor and the voters all
    work from the price the trade would be placed at. Held to today's close (Taylor's paper pilot sells
    25 minutes before it). The case stays dated by the last finished session so the settle step finds
    today's session as 'the session after'."""
    closes = [round(c, 2) for _, c in bars[-(history - 1):]] + [round(move["price_usd"], 2)]
    bench = [round(c, 2) for _, c in (bench_bars or [])][-(BENCH_DAYS - 1):] + ([round(spy_price, 2)] if spy_price else [])
    as_of = bars[-1][0]
    return {"case_id": f"{ticker}-{today}-intraday", "ticker": ticker, "source": "Alpaca market data (real, intraday)",
            "as_of": as_of, "horizon": "today's close", "benchmark": "S&P 500", "benchmark_expected_return_pct": 0.02,
            "prior_closes_usd": closes[-3:], "price_history_usd": closes, "benchmark_history_usd": bench,
            "research": [], "intraday": {"day": today, "price_usd": move["price_usd"], "at": move.get("at", ""),
                                         "move_pct": move["move_pct"], "sigma": move["sigma"]}}


def news_window_start(last_check, now, longest=timedelta(minutes=90)):
    """News since the last run, never more than 90 minutes back (a missed run should not wake on stale news)."""
    floor = now - longest
    if not last_check:
        return floor
    try:
        t = datetime.fromisoformat(last_check.replace("Z", "+00:00"))
    except ValueError:
        return floor
    return max(t, floor)


# ------------------------------------------------------------------ the money

class DayBudget:
    """Hard daily cap on paid calls across every run of the day (the 7:07 AM round included).

    spent_today: what costs.json already has for today (every agent). A paid round may start only if its
    worst case still fits; the per-round caps handed to Claude and Grok are cut to what is left, and both
    refuse a call before it could pass them, so the day can never go over."""

    def __init__(self, cap_usd, spent_today, month_cap_usd=None, spent_month=0.0):
        self.cap, self.spent = float(cap_usd), float(spent_today)
        self.month_cap, self.spent_month = month_cap_usd, float(spent_month)

    def left(self):
        left = self.cap - self.spent
        if self.month_cap is not None:
            left = min(left, self.month_cap - self.spent_month)
        return max(0.0, round(left, 6))

    def can_start(self, worst_case):
        return self.left() >= worst_case

    def add(self, usd):
        self.spent += usd
        self.spent_month += usd


def costs_today(costs, day):
    """(today's paid spend, this month's) from costs.json's by_day."""
    by_day = (costs or {}).get("by_day") or {}
    today = sum(v for v in (by_day.get(day) or {}).values() if isinstance(v, (int, float)))
    month = sum(v for d, agents in by_day.items() if d[:7] == day[:7]
                for v in agents.values() if isinstance(v, (int, float)))
    return round(today, 6), round(month, 6)


def utc_iso(now=None):
    return (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat()
