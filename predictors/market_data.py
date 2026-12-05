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
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DATA_URL = "https://data.alpaca.markets/v2/stocks/bars"
DEFAULT_TICKERS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL"]  # large S&P 500 / Nasdaq-100 names
BENCHMARK = "SPY"  # S&P 500 ETF
HISTORY_DAYS = 60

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

    def _get(self, params):
        req = urllib.request.Request(f"{DATA_URL}?{urllib.parse.urlencode(params)}", headers={
            "APCA-API-KEY-ID": self.key_id, "APCA-API-SECRET-KEY": self.secret, "Accept": "application/json"})
        try:
            with self.opener(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:300]
            hint = {401: " (keys wrong or not paper keys?)", 403: " (this feed is not on your plan; try --feed iex)",
                    429: " (rate limited; wait a minute)"}.get(e.code, "")
            raise MarketDataError(f"Alpaca data HTTP {e.code}{hint}: {body}") from None
        except urllib.error.URLError as e:
            raise MarketDataError(f"Alpaca data unreachable: {e.reason}") from None

    def daily_closes(self, symbols, days=HISTORY_DAYS + 1, now=None):
        """{symbol: [(YYYY-MM-DD, close), ...]} oldest first, only finished sessions, last `days` of them."""
        now = now or datetime.now(timezone.utc)
        end = now - timedelta(minutes=16)
        start = end - timedelta(days=int(days * 1.6) + 10)
        params = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "adjustment": "all", "feed": self.feed, "limit": 10000}
        out = {s: [] for s in symbols}
        while True:
            page = self._get(params)
            for sym, bars in (page.get("bars") or {}).items():
                out.setdefault(sym, []).extend((b["t"][:10], float(b["c"])) for b in bars)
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
    closes = [round(c, 2) for _, c in past]
    outcome = {"close_usd": round(out_close, 2), "date": out_date}
    bench = dict(bench_bars or [])
    if decide_date in bench and out_date in bench:
        outcome["benchmark_return_pct"] = _pct(bench[decide_date], bench[out_date])
    return {"case_id": f"{symbol}-{decide_date}", "ticker": symbol, "source": "Alpaca market data (real)",
            "as_of": decide_date, "horizon": "next session close", "benchmark": "S&P 500",
            "benchmark_expected_return_pct": 0.05, "prior_closes_usd": closes[-3:], "price_history_usd": closes,
            "research": [], "outcome": outcome}


def live_case(symbol, bars, history=HISTORY_DAYS):
    """Latest real closes, no outcome yet: for Clayton's forecast of the next session."""
    closes = [round(c, 2) for _, c in bars[-history:]]
    return {"case_id": f"{symbol}-{bars[-1][0]}", "ticker": symbol, "source": "Alpaca market data (real)",
            "as_of": bars[-1][0], "horizon": "next session close", "benchmark": "S&P 500",
            "benchmark_expected_return_pct": 0.05, "prior_closes_usd": closes[-3:], "price_history_usd": closes,
            "research": []}


def alpaca_cases(tickers=None, mode="replay", data=None, feed="iex"):
    tickers = [t.upper() for t in (tickers or DEFAULT_TICKERS)]
    data = data or AlpacaData(feed=feed)
    bars = data.daily_closes(sorted(set(tickers + [BENCHMARK])))
    missing = [t for t in tickers if not bars.get(t)]
    if missing:
        raise MarketDataError(f"no prices for {', '.join(missing)} (check the ticker symbols)")
    if mode == "live":
        return [live_case(t, bars[t]) for t in tickers]
    return [replay_case(t, bars[t], bars.get(BENCHMARK)) for t in tickers]


def add_source_args(ap):
    ap.add_argument("--source", choices=["practice", "alpaca"], default="practice",
                    help="practice (fictional, default) or alpaca (real prices; needs Alpaca paper keys)")
    ap.add_argument("--tickers", help=f"comma list for --source alpaca (default {','.join(DEFAULT_TICKERS)})")
    ap.add_argument("--feed", choices=["iex", "sip"], default="iex", help="Alpaca data feed (default iex, free)")


def tickers_arg(s):
    return [t.strip().upper() for t in s.split(",") if t.strip()] if s else None
