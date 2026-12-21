"""Real stock prices from Alpaca's market data API (free with a paper account). Read-only: no orders.

Builds cases in the same shape as predictors/cases.py, so prediction_round.py and
council_round.py can run on real closes instead of the fictional practice stocks.

Keys (paper account, from https://app.alpaca.markets > Paper > API Keys):
    ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY
    (also accepted: APCA_API_KEY_ID / APCA_API_SECRET_KEY, ALPACA_API_KEY / ALPACA_SECRET_KEY)

Replay cases: the agents decide at the second-to-last trading day's close, using the
60 closes up to then, and the outcome is the last close that has already happened.
So a full round (predict, vote, simulated trade, review) runs today on real prices,
and nothing about the outcome is visible to the agents before they lock their calls.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DATA_URL = "https://data.alpaca.markets/v2/stocks/bars"
NEWS_URL = "https://data.alpaca.markets/v1beta1/news"
SNAPSHOT_URL = "https://data.alpaca.markets/v2/stocks/snapshots"
DEFAULT_TICKERS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL"]  # large S&P 500 / Nasdaq-100 names
BENCHMARK = "SPY"  # S&P 500 ETF
SETUP_DAYS = 260     # a 52-week high needs 253 sessions
HISTORY_DAYS = 260   # Clayton needs a year of closes (251+) to make a call; only he reads the long history
BENCH_DAYS = 6       # SPY closes given to Clayton (his model uses SPY's last 1 and 5 days)

# Nasdaq-100 members (approximate; the index changes every December, so edit freely).
# Symbols Alpaca returns no prices for are skipped by the scan.
NASDAQ100 = """AAPL ABNB ADBE ADI ADP ADSK AEP AMAT AMD AMGN AMZN APP ARM ASML AVGO AXON AZN BIIB BKNG BKR
CCEP CDNS CDW CEG CHTR CMCSA COST CPRT CRWD CSCO CSGP CSX CTAS CTSH DASH DDOG DXCM EA EXC FANG FAST FTNT
GEHC GFS GILD GOOG GOOGL HON IDXX INTC INTU ISRG KDP KHC KLAC LIN LRCX LULU MAR MCHP MDLZ MELI META MNST
MRVL MSFT MSTR MU NFLX NVDA NXPI ODFL ON ORLY PANW PAYX PCAR PDD PEP PLTR PYPL QCOM REGN ROP ROST SBUX
SHOP SNPS TEAM TMUS TRI TSLA TTD TTWO TXN VRSK VRTX WBD WDAY XEL ZS""".split()
SP500_FILE = os.path.join(os.path.dirname(__file__), "data", "sp500.txt")
SP500_SOURCE = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


def sp500():
    with open(SP500_FILE) as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]


def universe(name):
    """Tickers for a scan: nasdaq100, sp500, or both (deduplicated)."""
    lists = {"nasdaq100": NASDAQ100, "sp500": sp500()}
    names = list(lists) if name == "both" else [name]
    return list(dict.fromkeys(t for n in names for t in lists[n]))


def refresh_sp500():
    """Rewrite data/sp500.txt from the public constituents list."""
    import csv
    import io
    with urllib.request.urlopen(SP500_SOURCE, timeout=30) as r:
        rows = list(csv.DictReader(io.StringIO(r.read().decode())))
    syms = [r["Symbol"].strip().replace("-", ".") for r in rows if r.get("Symbol")]
    if len(syms) < 450:
        raise MarketDataError(f"refusing to save a short S&P 500 list ({len(syms)} symbols)")
    with open(SP500_FILE, "w") as f:
        f.write(f"# S&P 500 symbols, from github.com/datasets/s-and-p-500-companies (snapshot "
                f"{datetime.now(timezone.utc):%Y-%m-%d}).\n# Refresh: python3 -m predictors.market_data --refresh-sp500\n")
        f.write("\n".join(syms) + "\n")
    return syms

KEY_NAMES = [("ALPACA_API_KEY_ID", "ALPACA_API_SECRET_KEY"), ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY"),
             ("ALPACA_API_KEY", "ALPACA_SECRET_KEY")]


class MarketDataError(RuntimeError):
    pass


def keys_from_env(env=None):
    env = os.environ if env is None else env
    for k, s in KEY_NAMES:
        if env.get(k) and env.get(s):
            return env[k], env[s]
    return None, None


class AlpacaData:
    """Daily bars from Alpaca. feed 'iex' works on every free account; 'sip' (all US exchanges)
    is also free for data older than 15 minutes, which daily closes of past days are."""

    def __init__(self, key_id=None, secret=None, feed="iex", opener=None):
        if not key_id or not secret:
            key_id, secret = keys_from_env()
        if not key_id or not secret:
            raise MarketDataError("Alpaca keys not set: add ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY")
        self.key_id, self.secret, self.feed = key_id, secret, feed
        self.opener = opener or urllib.request.urlopen

    def _get(self, params, url=DATA_URL, retries=4):
        """One request; on HTTP 429 (the free plan allows 200 a minute) wait and try again."""
        for attempt in range(retries + 1):
            try:
                return self._get_once(params, url)
            except urllib.error.HTTPError as e:
                if e.code != 429 or attempt == retries:
                    raise self._error(e) from None
                time.sleep(int(e.headers.get("Retry-After") or 0) or 15 * (attempt + 1))
            except urllib.error.URLError as e:
                raise MarketDataError(f"Alpaca data unreachable: {e.reason}") from None

    def _get_once(self, params, url):
        req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers={
            "APCA-API-KEY-ID": self.key_id, "APCA-API-SECRET-KEY": self.secret, "Accept": "application/json"})
        with self.opener(req, timeout=30) as r:
            return json.loads(r.read().decode())

    @staticmethod
    def _error(e):
        body = e.read().decode(errors="replace")[:300]
        hint = {401: " (keys wrong or not paper keys?)", 403: " (this feed is not on your plan; try --feed iex)",
                429: " (rate limited; wait a minute)"}.get(e.code, "")
        return MarketDataError(f"Alpaca data HTTP {e.code}{hint}: {body}")

    def daily_closes(self, symbols, days=HISTORY_DAYS + 1, now=None):
        """{symbol: [(YYYY-MM-DD, close), ...]} oldest first, only finished sessions, last `days` of them."""
        return {s: [(b[0], b[4]) for b in bars] for s, bars in self.daily_bars(symbols, days, now).items()}

    def daily_bars(self, symbols, days=HISTORY_DAYS + 1, now=None, feed=None):
        """{symbol: [(YYYY-MM-DD, open, high, low, close, volume), ...]}, like daily_closes. feed overrides
        the default feed (the setup check uses "sip": full-market volume, free for bars older than 15 minutes)."""
        now = now or datetime.now(timezone.utc)
        end = now - timedelta(minutes=16)
        start = end - timedelta(days=int(days * 1.6) + 10)
        params = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "adjustment": "all", "feed": feed or self.feed, "limit": 10000}
        out = {s: [] for s in symbols}
        for i in range(0, len(symbols), 100):  # 100 symbols per request keeps URLs short
            params["symbols"] = ",".join(symbols[i:i + 100])
            params.pop("page_token", None)
            while True:
                page = self._get(params)
                for sym, bars in (page.get("bars") or {}).items():
                    out.setdefault(sym, []).extend((b["t"][:10], float(b.get("o", b["c"])), float(b.get("h", b["c"])),
                                                    float(b.get("l", b["c"])), float(b["c"]), float(b.get("v") or 0))
                                                   for b in bars)
                token = page.get("next_page_token")
                if not token:
                    break
                params["page_token"] = token
        today = _ny_date(now)
        for sym in out:
            bars = sorted(set(out[sym]))
            if bars and bars[-1][0] == today and not _ny_closed(now):
                bars = bars[:-1]  # today's bar is still moving
            out[sym] = bars[-days:]
        return out


    def news(self, symbols, start, end, max_pages=20):
        """Alpaca news articles (Benzinga) for these symbols between two UTC datetimes, newest first."""
        if len(symbols) > 100:
            seen, out = set(), []
            for i in range(0, len(symbols), 100):
                for a in self.news(symbols[i:i + 100], start, end, max_pages):
                    if a.get("id") not in seen:
                        seen.add(a.get("id"))
                        out.append(a)
            return out
        params = {"symbols": ",".join(symbols), "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "limit": 50, "sort": "desc",
                  "include_content": "false"}
        out = []
        for _ in range(max_pages):
            page = self._get(params, url=NEWS_URL)
            out.extend(page.get("news") or [])
            token = page.get("next_page_token")
            if not token:
                break
            params["page_token"] = token
        return out

    def snapshots(self, symbols):
        """Latest price for each symbol during the day: {symbol: {price_usd, at, prev_close_usd, open_usd,
        volume, prev_volume}}. One request per 100 symbols; symbols with no trade are left out."""
        out = {}
        for i in range(0, len(symbols), 100):
            page = self._get({"symbols": ",".join(symbols[i:i + 100]), "feed": self.feed}, url=SNAPSHOT_URL)
            for sym, snap in (page or {}).items():
                trade, day, prev = (snap or {}).get("latestTrade") or {}, (snap or {}).get("dailyBar") or {}, \
                    (snap or {}).get("prevDailyBar") or {}
                if not trade.get("p") or not prev.get("c"):
                    continue
                out[sym] = {"price_usd": float(trade["p"]), "at": trade.get("t", ""),
                            "prev_close_usd": float(prev["c"]), "prev_day": (prev.get("t") or "")[:10],
                            "open_usd": float(day.get("o") or 0) or None, "day": (day.get("t") or "")[:10],
                            "volume": int(day.get("v") or 0), "prev_volume": int(prev.get("v") or 0)}
        return out

    def sessions_after(self, symbols, after_day, now=None):
        """{symbol: [(YYYY-MM-DD, open, close), ...]} for finished sessions after `after_day`, oldest first
        (used to settle a decision made before the open: fill at the open, score on the close)."""
        now = now or datetime.now(timezone.utc)
        end = now - timedelta(minutes=16)
        start = close_time_utc(after_day) + timedelta(hours=1)
        out = {s: [] for s in symbols}
        if start >= end:
            return out
        params = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "adjustment": "all", "feed": self.feed, "limit": 10000}
        while True:
            page = self._get(params)
            for sym, bars in (page.get("bars") or {}).items():
                out.setdefault(sym, []).extend((b["t"][:10], float(b["o"]), float(b["c"])) for b in bars)
            token = page.get("next_page_token")
            if not token:
                break
            params["page_token"] = token
        today = _ny_date(now)
        for sym in out:
            bars = sorted(b for b in set(out[sym]) if b[0] > after_day)
            if bars and bars[-1][0] == today and not _ny_closed(now):
                bars = bars[:-1]
            out[sym] = bars
        return out


def close_time_utc(day):
    """4 PM New York on YYYY-MM-DD, as a UTC datetime (the session close)."""
    noon = datetime.strptime(day, "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc)
    return datetime.strptime(day, "%Y-%m-%d").replace(hour=16, tzinfo=timezone.utc) - _ny_offset(noon)


def _ny_offset(now):
    """US Eastern offset (DST from 2nd Sunday of March to 1st Sunday of November)."""
    y = now.year
    mar = datetime(y, 3, 8, 7, tzinfo=timezone.utc)
    nov = datetime(y, 11, 1, 6, tzinfo=timezone.utc)
    dst_start = mar + timedelta(days=(6 - mar.weekday()) % 7)
    dst_end = nov + timedelta(days=(6 - nov.weekday()) % 7)
    return timedelta(hours=-4 if dst_start <= now < dst_end else -5)


def _ny_date(now):
    return (now + _ny_offset(now)).strftime("%Y-%m-%d")


def _ny_closed(now):
    ny = now + _ny_offset(now)
    return ny.hour > 16 or (ny.hour == 16 and ny.minute >= 15)


def _pct(a, b):
    return round((b / a - 1) * 100, 3)


def replay_case(symbol, bars, bench_bars=None, history=HISTORY_DAYS):
    """A case decided at the second-to-last close, scored on the last close (already known)."""
    if len(bars) < 25:
        raise MarketDataError(f"{symbol}: only {len(bars)} daily closes came back; need at least 25")
    past, (out_date, out_close) = bars[:-1][-history:], bars[-1]
    decide_date = past[-1][0]
    window = (close_time_utc(past[-2][0]), close_time_utc(decide_date))
    closes = [round(c, 2) for _, c in past]
    outcome = {"close_usd": round(out_close, 2), "date": out_date}
    bench = dict(bench_bars or [])
    bench_hist = [round(c, 2) for d, c in (bench_bars or []) if d <= decide_date][-BENCH_DAYS:]
    if decide_date in bench and out_date in bench:
        outcome["benchmark_return_pct"] = _pct(bench[decide_date], bench[out_date])
    return {"case_id": f"{symbol}-{decide_date}", "ticker": symbol, "source": "Alpaca market data (real)",
            "as_of": decide_date, "horizon": "next session close", "benchmark": "S&P 500",
            "benchmark_expected_return_pct": 0.05, "prior_closes_usd": closes[-3:], "price_history_usd": closes,
            "benchmark_history_usd": bench_hist, "research": [], "outcome": outcome, "_news_window": window}


def live_case(symbol, bars, history=HISTORY_DAYS, now=None, bench_bars=None):
    """Latest real closes, no outcome yet: for Clayton's forecast of the next session."""
    closes = [round(c, 2) for _, c in bars[-history:]]
    bench_hist = [round(c, 2) for d, c in (bench_bars or []) if d <= bars[-1][0]][-BENCH_DAYS:]
    window = (close_time_utc(bars[-1][0]), now or datetime.now(timezone.utc))
    return {"case_id": f"{symbol}-{bars[-1][0]}", "ticker": symbol, "source": "Alpaca market data (real)",
            "as_of": bars[-1][0], "horizon": "next session close", "benchmark": "S&P 500",
            "benchmark_expected_return_pct": 0.05, "prior_closes_usd": closes[-3:], "price_history_usd": closes,
            "benchmark_history_usd": bench_hist, "research": [], "_news_window": window}


def scan_score(case, stats):
    """How promising a case looks before any vote: a Clayton call counts most, then
    how much single-stock news there is and how one-sided it is."""
    from .headlines import research_lean
    confident = stats["call"]
    net = sum(research_lean(r) for r in case["research"])
    return round(2.0 * confident + 0.2 * min(len(case["research"]), 5) + 0.3 * min(abs(net), 3)
                 + min(abs(stats["z"]), 0.2) * 2.5, 3)


def bars_through(bars, decide_on):
    """Cut a stock's bars so the decision close is `decide_on` (YYYY-MM-DD) and the outcome is the next session."""
    days = [d for d, _ in bars]
    if decide_on not in days:
        raise MarketDataError(f"{decide_on} is not a trading day in the data (closes near it: "
                              f"{', '.join(d for d in days if abs((datetime.fromisoformat(d) - datetime.fromisoformat(decide_on)).days) <= 4)})")
    i = days.index(decide_on)
    if i + 1 >= len(bars):
        raise MarketDataError(f"no session after {decide_on} has closed yet, so there is no outcome to score")
    return bars[:i + 2]


def attach_setups(cases, data, log=lambda msg: None, feed="sip", shorts=0, short_max_usd=150.0):
    """Mark each live case whose last session was a gap-and-go or a breakout (predictors/setups.py):
    case["setup"] = {"name", "why", "hold_days", ...}. Needs a year of full bars (open, volume); one extra free
    request per 100 stocks. Returns the number found; on a data error the check is skipped (logged).
    shorts: in a bear market, also mark this many of the busiest stocks at a new 52-week low as shorts."""
    from .setups import detect, detect_short
    if not cases or not hasattr(data, "daily_bars"):
        return 0
    try:
        bars = data.daily_bars(sorted({c["ticker"] for c in cases}), days=SETUP_DAYS, feed=feed)
    except MarketDataError as e:
        log(f"Setup check skipped (no full bars): {e}")
        return 0
    found, lows = 0, []
    for c in cases:
        b = [x for x in bars.get(c["ticker"]) or [] if x[0] <= c["as_of"]]
        if not b or b[-1][0] != c["as_of"]:
            continue
        if setup := detect(b):
            c["setup"] = setup
            found += 1
        elif shorts and (setup := detect_short(b, max_price=short_max_usd)):
            lows.append((setup, c))
    lows.sort(key=lambda x: -x[0]["volume_x"])
    for setup, c in lows[:shorts]:
        c["setup"] = setup
    return found + len(lows[:shorts])


def alpaca_cases(tickers=None, mode="replay", data=None, feed="iex", news=False, scan=None, top=5, log=None,
                 decide_on=None, setups=False, shorts=0, short_max_usd=150.0):
    """Real cases. decide_on='YYYY-MM-DD' replays a past day: the agents decide at that close and the
    outcome is the next session's close (nothing after the decision close is put in the case). scan='nasdaq100', 'sp500' or 'both' looks at every stock in the index and keeps the `top` most
    promising (scan_score); news=True has Dillon attach the session's headlines from Alpaca."""
    from .clayton_stats import analyze
    log = log or (lambda msg: None)
    data = data or AlpacaData(feed=feed)
    if scan:
        tickers = universe(scan)
    tickers = [t.upper() for t in (tickers or DEFAULT_TICKERS)]
    if decide_on and mode == "replay":
        # Fetch a little past the decision day, then cut each series at the day after it.
        until = min(datetime.now(timezone.utc), close_time_utc(decide_on) + timedelta(days=10))
        bars = data.daily_closes(sorted(set(tickers + [BENCHMARK])), days=HISTORY_DAYS + 12, now=until)
        cut = {}
        for s, b in bars.items():
            if len(b) < 25:
                continue
            try:
                cut[s] = bars_through(b, decide_on) if s in tickers or s == BENCHMARK else b
            except MarketDataError:
                if not scan or s == BENCHMARK:
                    raise
                log(f"Skipped {s}: no close on {decide_on} (halted, delisted or not listed yet)")
        bars = cut
    else:
        bars = data.daily_closes(sorted(set(tickers + [BENCHMARK])))
    latest = (bars.get(BENCHMARK) or [("", 0)])[-1][0]
    stale = [t for t in tickers if bars.get(t) and latest and bars[t][-1][0] < latest]
    if stale and scan:
        log(f"Skipped {len(stale)} stock(s) with no close on {latest} (delisted, merged or halted): "
            + ", ".join(stale[:10]) + (" ..." if len(stale) > 10 else ""))
        tickers = [t for t in tickers if t not in stale]
    bad = [t for t in tickers if any(not (c > 0) for _, c in (bars.get(t) or []))]
    if bad and scan:
        # A zero, negative or missing close breaks the log-price math (math domain error); skip the stock.
        log(f"Skipped {len(bad)} stock(s) with a bad close in their history: " + ", ".join(bad[:10]))
        tickers = [t for t in tickers if t not in bad]
    missing = [t for t in tickers if len(bars.get(t) or []) < 25]
    if missing and not scan:
        raise MarketDataError(f"no prices for {', '.join(missing)} (check the ticker symbols)")
    tickers = [t for t in tickers if t not in missing]
    if mode == "live":
        cases = [live_case(t, bars[t], bench_bars=bars.get(BENCHMARK)) for t in tickers]
    else:
        cases = [replay_case(t, bars[t], bars.get(BENCHMARK)) for t in tickers]
    if news:
        from .dillon_news import attach_news
        attach_news(cases, data)
    if setups and mode == "live":
        n = attach_setups(cases, data, log, shorts=shorts, short_max_usd=short_max_usd)
        log(f"Setups found: {n} ("
            + (", ".join(f"{c['ticker']} {c['setup']['name']}" for c in cases if c.get("setup"))[:400] or "none")
            + ")")
    if scan:
        scored, failed = [], []
        for c in cases:  # one stock with odd data must not stop the whole scan
            try:
                scored.append((scan_score(c, analyze(c["price_history_usd"], c.get("benchmark_history_usd"))), c))
            except (ValueError, ZeroDivisionError, KeyError) as e:
                failed.append(f"{c['ticker']} ({e})")
        if failed:
            log(f"Clayton could not score {len(failed)} stock(s), skipped: " + ", ".join(failed[:10]))
        # A tested setup goes first (gap-and-go, then breakouts, then bear-market shorts, by volume), then Clayton's scan score.
        rank = {"gap_and_go": 3, "breakout": 2, "breakdown_short": 1}
        scored.sort(key=lambda x: (-rank.get((x[1].get("setup") or {}).get("name"), 0),
                                   -(x[1].get("setup") or {}).get("volume_x", 0), -x[0]))
        log(f"Scanned {len(cases)} stocks ({scan})" + (f" ({len(missing)} had no prices)" if missing else "")
            + "; most promising: " + ", ".join(f"{c['ticker']} {sc:g}" for sc, c in scored[:top]))
        cases = [c for _, c in scored[:top]]
    for c in cases:
        c.pop("_news_window", None)
    return cases


def add_source_args(ap):
    ap.add_argument("--source", choices=["practice", "alpaca"], default="practice",
                    help="practice (fictional, default) or alpaca (real prices; needs Alpaca paper keys)")
    ap.add_argument("--tickers", help=f"comma list for --source alpaca (default {','.join(DEFAULT_TICKERS)})")
    ap.add_argument("--feed", choices=["iex", "sip"], default="iex", help="Alpaca data feed (default iex, free)")
    ap.add_argument("--news", action="store_true", help="Dillon attaches real headlines from Alpaca news (free)")
    ap.add_argument("--scan", choices=["nasdaq100", "sp500", "both"], help="scan the index and keep the --top most promising")
    ap.add_argument("--top", type=int, default=5, help="how many stocks a --scan keeps (default 5)")
    ap.add_argument("--decide-on", metavar="YYYY-MM-DD",
                    help="replay a past day: decide at that close, scored on the next session's close")


def tickers_arg(s):
    return [t.strip().upper() for t in s.split(",") if t.strip()] if s else None


if __name__ == "__main__":
    import sys
    if "--refresh-sp500" in sys.argv:
        print(f"Saved {len(refresh_sp500())} S&P 500 symbols to {SP500_FILE}")
