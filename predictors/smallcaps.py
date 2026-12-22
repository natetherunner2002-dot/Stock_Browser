"""Smaller US companies for Quinn: who counts as one, and what they filed lately. SEC and Alpaca data, free, no model.

Rules, fixed on 2026-12-21 before the first call was made:
    size       market value $150 million to $2 billion, not in the S&P 500 or Nasdaq-100, on NYSE or Nasdaq
    not junk   share price $5 or more, at least $1 million traded a day, a year of prices, not a blank-check company,
               and not a stock that has doubled in the last month (the usual look of a pump)
"""
import json
import re
from datetime import datetime, timedelta

from .filings import FORMS, FilingError
from .market_data import universe

EXCHANGE_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
INDEX_URL = "https://www.sec.gov/Archives/edgar/daily-index/{y}/QTR{q}/form.{d}.idx"
FRAME_URL = "https://data.sec.gov/api/xbrl/frames/{tag}/shares/{frame}.json"
SHARES = "dei/EntityCommonStockSharesOutstanding"
WEIGHTED = "us-gaap/WeightedAverageNumberOfSharesOutstandingBasic"   # for companies that leave the cover figure out
MIN_CAP, MAX_CAP = 150e6, 2e9
MIN_PRICE, MIN_DOLLARS, MIN_SESSIONS = 5.0, 1e6, 250
BLANK_CHECK = "6770"
HORIZON = 20          # sessions: the idea is that the news reaches the price slowly, so five would be too short
INDEX = "IWM"         # Russell 2000 fund, so that small stocks moving together doesn't look like skill
# Round-trip cost by average dollars traded a day: the 75th-percentile quoted spread of 80 samples per row (Dec 15
# and 18, 2026, 11 AM and 2 PM), rounded up.
COSTS = ((3e6, 1.55), (10e6, 0.75), (30e6, 0.40), (float("inf"), 0.25))


def listed(edgar):
    """{CIK: ticker} for NYSE and Nasdaq companies outside the big indexes (each company's first, main ticker)."""
    d = json.loads(edgar.get(EXCHANGE_URL))
    col = {n: i for i, n in enumerate(d["fields"])}
    big, out, skip = set(universe("both")), {}, set()
    for r in d["data"]:
        cik, t = int(r[col["cik"]]), str(r[col["ticker"]]).upper().replace("-", ".")
        if t in big:
            skip.add(cik)
        if cik not in out and r[col["exchange"]] in ("NYSE", "Nasdaq") and re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", t):
            out[cik] = t
    return {c: t for c, t in out.items() if c not in skip}


def shares(edgar, today):
    """{CIK: shares outstanding}, the newest figure in the last four quarters."""
    y, q = int(today[:4]), (int(today[5:7]) - 1) // 3 + 1
    quarters = []
    for _ in range(4):
        q -= 1
        if q == 0:
            y, q = y - 1, 4
        quarters.append(f"CY{y}Q{q}")
    out = {}
    for tag, suffix in ((SHARES, "I"), (WEIGHTED, "")):
        for quarter in quarters:
            try:
                rows = json.loads(edgar.get(FRAME_URL.format(tag=tag, frame=quarter + suffix)))["data"]
            except FilingError:
                continue
            for r in rows:
                if r["val"] > 0:
                    out.setdefault(int(r["cik"]), float(r["val"]))
    if not out:
        raise FilingError("no share counts")
    return out


def filers(edgar, day):
    """{CIK: {forms}} of the 8-Ks, 10-Qs and 10-Ks filed on YYYY-MM-DD, or None when there is no index (weekends,
    holidays, or not published yet: the SEC posts it at about 10 PM New York)."""
    try:
        text = edgar.get(INDEX_URL.format(y=day[:4], q=(int(day[5:7]) - 1) // 3 + 1, d=day.replace("-", "")))
    except FilingError:
        return None
    out = {}
    for line in text.split("\n"):
        m = re.match(r"(8-K|10-Q|10-K)\s+.*\s(\d+)\s+\d{4}-?\d{2}-?\d{2}\s+edgar/", line)
        if m:
            out.setdefault(int(m[2]), set()).add(m[1])
    return out


def recent_filers(edgar, today, days=4):
    """The same over the last `days` calendar days, together."""
    out, seen = {}, []
    for k in range(days):
        day = (datetime.fromisoformat(today) - timedelta(days=k)).strftime("%Y-%m-%d")
        if (f := filers(edgar, day)) is not None:
            seen.append(day)
            for c, forms in f.items():
                out.setdefault(c, set()).update(forms)
    return out, seen


def why_not(bars, count):
    """The first rule this stock breaks, or None when it qualifies. bars: daily, oldest first."""
    if len(bars) < MIN_SESSIONS:
        return "less than a year of prices"
    price = bars[-1][4]
    if price < MIN_PRICE:
        return "under $5"
    if not MIN_CAP <= price * count <= MAX_CAP:
        return "not $150M-$2B"
    if dollars(bars) < MIN_DOLLARS:
        return "barely trades"
    if price > 2 * bars[-21][4]:
        return "doubled in a month"
    return None


def dollars(bars):
    """Average dollars traded a day over 20 sessions."""
    return sum(b[4] * b[5] for b in bars[-20:]) / 20


def cost(bars):
    d = dollars(bars)
    return next(c for limit, c in COSTS if d < limit)


__all__ = ["cost", "HORIZON", "INDEX", "FORMS", "listed", "shares", "filers", "recent_filers", "why_not", "dollars", "BLANK_CHECK"]
