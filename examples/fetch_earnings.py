"""Earnings dates from SEC EDGAR (8-K item 2.02 acceptance times), for the signal lab. Free, read-only.

    python3 examples/fetch_earnings.py --bars runs/bars.json.gz --out runs/earnings.json.gz

See examples/fetch_events.py for the output format. Runs in the "Signal earnings" workflow.
"""
import argparse
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_events  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bars", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--user-agent", default="Stock_Browser research github-actions@users.noreply.github.com")
    a = ap.parse_args()
    fetch_events.SEC_UA = a.user_agent
    with gzip.open(a.bars, "rt") as f:
        symbols = sorted(s for s in json.load(f)["bars"] if s != "SPY")
    res = fetch_events.earnings(symbols)
    with gzip.open(a.out, "wt") as f:
        json.dump(res, f, separators=(",", ":"))
