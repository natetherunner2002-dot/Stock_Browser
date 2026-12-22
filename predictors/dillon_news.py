"""Dillon (news research) on real headlines from Alpaca's free news feed (Benzinga). Read-only.

Dillon is Drew's agent: this file only turns Alpaca news into research reports in the same
shape the practice cases use ({agent, ticker, source, timestamp, finding, uncertainty, links}),
so Patrick and Matthew argue over real headlines. No model is called and it costs nothing.

Only news published before the decision is used: for a replay case, between the previous
session's close and the decision close; for a live case, since the last close.
"""

from .headlines import read

MAX_PER_TICKER = 5          # newest headlines kept per stock
MAX_SYMBOLS_PER_ARTICLE = 3  # skip market wraps that list many tickers


def reports_from_articles(articles, ticker, everything=False):
    """Turn Alpaca news articles into Dillon's research reports for one ticker. Each carries its reading
    (predictors/headlines.py): what it is about and which way it leans. Headlines where the company only rates
    somebody else ("Goldman Sachs Downgrades Target") are left out unless everything=True."""
    out = []
    for a in articles:
        syms = a.get("symbols") or []
        if ticker not in syms or len(syms) > MAX_SYMBOLS_PER_ARTICLE:
            continue
        headline = (a.get("headline") or "").strip()
        if not headline:
            continue
        reading = read(headline, ticker)
        if reading["about"] == "other" and not everything:
            continue
        summary = (a.get("summary") or "").strip()
        finding = headline if not summary or summary in headline else f"{headline}. {summary}"
        out.append({
            "agent": "Dillon", "ticker": ticker,
            "source": f"{(a.get('source') or 'news').title()} via Alpaca",
            "timestamp": a.get("created_at", ""),
            "finding": finding[:400],
            "uncertainty": ("Headline only; Dillon has not checked it against other sources."
                            + (f" It doesn't name {ticker}'s company, so it may be about a brand it owns or a "
                               f"different firm." if reading["about"] == "unclear" else "")),
            "headline": headline[:300], "about": reading["about"], "lean": reading["lean"],
            "links": [a["url"]] if a.get("url") else [],
        })
        if len(out) >= MAX_PER_TICKER:
            break
    return out


def attach_news(cases, data):
    """Fetch news once per time window and attach Dillon's reports to each case's research."""
    windows = {}
    for c in cases:
        windows.setdefault(c["_news_window"], []).append(c)
    for (start, end), group in windows.items():
        articles = data.news([c["ticker"] for c in group], start, end)
        for c in group:
            c["research"] = c.get("research", []) + reports_from_articles(articles, c["ticker"])
    return cases
