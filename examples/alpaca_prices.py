"""Check the Alpaca keys and show Clayton's next-session forecast on real prices. Free, read-only.

    python3 examples/alpaca_prices.py --scan both --top 10 --news   # S&P 500 + Nasdaq-100, best 10

    ALPACA_API_KEY_ID=... ALPACA_API_SECRET_KEY=... python3 examples/alpaca_prices.py
    python3 examples/alpaca_prices.py --tickers AAPL,MSFT,TSLA

Places no orders. For full rounds on real prices use --source alpaca on
prediction_round.py or council_round.py.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.clayton_stats import analyze  # noqa: E402
from predictors.market_data import DEFAULT_TICKERS, MarketDataError, alpaca_cases, tickers_arg  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tickers", help=f"comma list (default {','.join(DEFAULT_TICKERS)})")
    ap.add_argument("--feed", choices=["iex", "sip"], default="iex")
    ap.add_argument("--news", action="store_true", help="also show Dillon's headlines since the last close")
    ap.add_argument("--scan", choices=["nasdaq100", "sp500", "both"], help="scan an index, keep the --top best")
    ap.add_argument("--top", type=int, default=5)
    args = ap.parse_args(argv)
    try:
        cases = alpaca_cases(tickers_arg(args.tickers), mode="live", feed=args.feed, news=args.news,
                             scan=args.scan, top=args.top, log=print)
    except MarketDataError as e:
        print(f"Alpaca: {e}")
        return 1
    print(f"Alpaca keys work. Real daily closes, feed {args.feed}.\n")
    for c in cases:
        s = analyze(c["price_history_usd"], c.get("benchmark_history_usd"))
        call = (f"{'buy' if s['expected_return_pct'] > 0 else 'sell'} {s['expected_return_pct']:+.2f}%" if s["call"]
                else f"no call ({s['expected_return_pct']:+.2f}% is under the call bar)")
        print(f"{c['ticker']:6} last close ${s['last_usd']:<9g} ({c['as_of']}), {s['days']} days, "
              f"5d {s['return_5d_pct']:+.1f}%, 20d {s['return_20d_pct']:+.1f}%, vol {s['volatility_pct']:.2f}%/day")
        print(f"       Clayton next session: {call}, {abs(s['z']):.3f} vols; 50% range "
              f"${s['range50_usd'][0]:g}-${s['range50_usd'][1]:g}")
        for r in c["research"]:
            print(f"       Dillon: {r['finding'][:140]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
