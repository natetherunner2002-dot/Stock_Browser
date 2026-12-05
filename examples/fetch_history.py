"""Download years of real daily closes from Alpaca (read-only, free) into one gzipped JSON file.

Used by Clayton's tuning (predictors/clayton_tuning.py) so the walk-forward test can run
offline on the same data every time:

    python3 examples/fetch_history.py --scan both --days 1000 --out runs/history.json.gz

Output: {"feed": ..., "fetched_utc": ..., "closes": {SYMBOL: [[YYYY-MM-DD, close], ...]}}, oldest first,
split- and dividend-adjusted (adjustment=all).
"""
import argparse
import gzip
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.market_data import BENCHMARK, AlpacaData, MarketDataError, universe  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scan", choices=["nasdaq100", "sp500", "both"], default="both")
    ap.add_argument("--days", type=int, default=1000, help="trading days per stock (default 1000, about 4 years)")
    ap.add_argument("--feed", choices=["sip", "iex"], default="sip",
                    help="sip = all US exchanges (free for past days); falls back to iex if refused")
    ap.add_argument("--out", default="runs/history.json.gz")
    a = ap.parse_args()
    symbols = sorted(set(universe(a.scan) + [BENCHMARK]))
    feed = a.feed
    try:
        closes = AlpacaData(feed=feed).daily_closes(symbols, days=a.days)
    except MarketDataError as e:
        if feed != "sip":
            raise
        print(f"sip feed refused ({e}); using iex")
        feed = "iex"
        closes = AlpacaData(feed=feed).daily_closes(symbols, days=a.days)
    closes = {s: b for s, b in closes.items() if len(b) >= 300}
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with gzip.open(a.out, "wt") as f:
        json.dump({"feed": feed, "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "closes": closes}, f)
    lens = sorted(len(b) for b in closes.values())
    print(f"Saved {len(closes)} of {len(symbols)} symbols ({feed} feed), {sum(lens)} closes, "
          f"{lens[0]}-{lens[-1]} per stock, {min(b[0][0] for b in closes.values())} to "
          f"{max(b[-1][0] for b in closes.values())} -> {a.out}")


if __name__ == "__main__":
    main()
