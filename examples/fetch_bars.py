"""Download years of real daily bars (open, high, low, close, volume) from Alpaca (read-only, free)
into one gzipped JSON file, for the backtest (predictors/backtest.py).

The backtest needs more than closes: trades are bought at the next session's open, the 5% stop is
checked against the day's low (high for shorts), and the position is sold at that day's close.

    python3 examples/fetch_bars.py --scan both --days 1300 --out runs/bars.json.gz

Output: {"feed": ..., "fetched_utc": ..., "bars": {SYMBOL: [[YYYY-MM-DD, o, h, l, c, v], ...]}},
oldest first, split- and dividend-adjusted (adjustment=all). Sessions still trading are left out.
"""
import argparse
import gzip
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.market_data import BENCHMARK, AlpacaData, MarketDataError, _ny_closed, _ny_date, universe  # noqa: E402


def daily_bars(data, symbols, days, now=None):
    now = now or datetime.now(timezone.utc)
    end = now - timedelta(minutes=16)
    start = end - timedelta(days=int(days * 1.46) + 10)
    params = {"timeframe": "1Day", "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "adjustment": "all", "feed": data.feed, "limit": 10000}
    out = {s: {} for s in symbols}
    for i in range(0, len(symbols), 50):
        params["symbols"] = ",".join(symbols[i:i + 50])
        params.pop("page_token", None)
        while True:
            page = data._get(params)
            for sym, bars in (page.get("bars") or {}).items():
                for b in bars:
                    out.setdefault(sym, {})[b["t"][:10]] = [b["t"][:10], round(float(b["o"]), 4),
                                                            round(float(b["h"]), 4), round(float(b["l"]), 4),
                                                            round(float(b["c"]), 4), int(b.get("v") or 0)]
            token = page.get("next_page_token")
            if not token:
                break
            params["page_token"] = token
        print(f"  {min(i + 50, len(symbols))}/{len(symbols)} symbols", flush=True)
    today = _ny_date(now)
    res = {}
    for sym, by_day in out.items():
        bars = [by_day[d] for d in sorted(by_day)]
        if bars and bars[-1][0] == today and not _ny_closed(now):
            bars = bars[:-1]
        res[sym] = bars[-days:]
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scan", choices=["nasdaq100", "sp500", "both"], default="both")
    ap.add_argument("--days", type=int, default=1300, help="trading days per stock (default 1300, about 5 years)")
    ap.add_argument("--feed", choices=["sip", "iex"], default="sip")
    ap.add_argument("--out", default="runs/bars.json.gz")
    a = ap.parse_args()
    symbols = sorted(set(universe(a.scan) + [BENCHMARK]))
    feed = a.feed
    try:
        bars = daily_bars(AlpacaData(feed=feed), symbols, a.days)
    except MarketDataError as e:
        if feed != "sip":
            raise
        print(f"sip feed refused ({e}); using iex")
        feed = "iex"
        bars = daily_bars(AlpacaData(feed=feed), symbols, a.days)
    bars = {s: b for s, b in bars.items() if len(b) >= min(300, int(a.days * 0.9))}  # skip new listings
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with gzip.open(a.out, "wt") as f:
        json.dump({"feed": feed, "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "bars": bars}, f, separators=(",", ":"))
    lens = sorted(len(b) for b in bars.values())
    print(f"Saved {len(bars)} of {len(symbols)} symbols ({feed} feed), {sum(lens)} bars, {lens[0]}-{lens[-1]} per stock, "
          f"{min(b[0][0] for b in bars.values())} to {max(b[-1][0] for b in bars.values())} -> {a.out}")


if __name__ == "__main__":
    main()
