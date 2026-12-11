"""Chase: follows the money in Congress. Paper picks only, never orders.

The rule (the only version that passed the 2026 backtest, examples/congress_trades_study.py, 2026-12-11):
a stock purchase filed under the STOCK Act counts when a DIFFERENT member of Congress also filed a purchase
of the same stock in the 30 days before. Chase decides at the close of the first session after the filing
date, "buys" at the next open, and "sells" at the close 21 sessions later (about a month).

Data: CapitolStockWatch open dataset (CC BY 4.0), House + Senate periodic transaction reports.
"""
from __future__ import annotations

import csv
import io
import urllib.request
from datetime import date

DATA_URL = ("https://raw.githubusercontent.com/MichaelBMiner/capitol-stock-watch-open-data/HEAD/"
            "congress_trades_latest.csv")
WINDOW_DAYS = 30
HOLD = 21


def fetch_csv(url=DATA_URL, timeout=60):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def purchases(text):
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        if r.get("security_type") != "stock" or r.get("transaction_type") != "Purchase":
            continue
        if not r.get("ticker") or not r.get("filing_date"):
            continue
        out.append({"sym": r["ticker"].strip().upper().replace(".", "-"), "who": r["filer_name"],
                    "chamber": r.get("chamber", ""), "party": r.get("party", ""), "filed": r["filing_date"][:10],
                    "traded": (r.get("transaction_date") or "")[:10], "amount": r.get("amount_range", ""),
                    "link": r.get("filing_url", "")})
    return out


def cluster_signals(rows):
    """Purchases where another member bought the same stock with a filing in the 30 days before (inclusive)."""
    by_sym = {}
    for r in rows:
        by_sym.setdefault(r["sym"], []).append(r)
    out = []
    for sym, rs in by_sym.items():
        for r in rs:
            f = date.fromisoformat(r["filed"])
            others = [x for x in rs if x["who"] != r["who"]
                      and 0 <= (f - date.fromisoformat(x["filed"])).days <= WINDOW_DAYS]
            if others:
                out.append({**r, "with": sorted({x["who"] for x in others})})
    return out
