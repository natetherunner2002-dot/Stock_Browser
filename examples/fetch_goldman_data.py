"""Free data for the Goldman Sachs-style strategy study (examples/goldman_study.py). Nate asked 2026-12-13.

1. Daily bars for Goldman's own public strategy funds and SPY from Alpaca (read-only):
   GVIP = Goldman Sachs Hedge Industry VIP ETF (the "Hedge Fund VIP basket": the stocks that show up most
   often among hedge funds' top-10 holdings in 13F filings), GSLC = Goldman Sachs ActiveBeta US Large Cap
   (value + momentum + quality + low volatility factor blend), GSUS = Goldman's plain market-cap index fund.
2. Point-in-time fundamentals from SEC XBRL company facts (data.sec.gov works from GitHub runners with a
   User-Agent): yearly net income (10-K), total assets, shareholders' equity, gross profit, and shares
   outstanding, each with the date it was FILED so the study only uses what was public at the time.

    python3 examples/fetch_goldman_data.py runs/bars.json.gz runs/goldman_data.json.gz
"""
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

UA = {"User-Agent": "StockResearch research-script@example.com", "Accept-Encoding": "gzip"}
ETFS = ["GVIP", "GSLC", "GSUS", "SPY"]
FLOW = {"NetIncomeLoss": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
        "GrossProfit": ["GrossProfit"]}
STOCK = {"Assets": ["Assets"], "Equity": ["StockholdersEquity",
                                         "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]}


def get(url, tries=4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(2 * (k + 1))
        except Exception:  # noqa: BLE001
            time.sleep(2 * (k + 1))
    return None


def etf_bars():
    from examples.fetch_bars import daily_bars
    from predictors.market_data import AlpacaData, MarketDataError
    for feed in ("sip", "iex"):
        try:
            return daily_bars(AlpacaData(feed=feed), ETFS, 2600)
        except MarketDataError as e:
            print(f"{feed} feed refused: {e}")
    return {}


def days(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def series(facts, names, flow):
    """[[period_end, filed, value], ...] from the first concept name that has data. Flows: full fiscal
    years from 10-K filings only. Stocks (balance sheet): every 10-K / 10-Q value."""
    g = facts.get("us-gaap", {})
    for n in names:
        units = (g.get(n) or {}).get("units", {}).get("USD")
        if not units:
            continue
        out = []
        for u in units:
            if not u.get("filed") or not u.get("end"):
                continue
            if flow:
                if not u.get("start") or not (330 <= days(u["start"], u["end"]) <= 380):
                    continue
                if not str(u.get("form", "")).startswith("10-K"):
                    continue
            elif not str(u.get("form", "")).startswith(("10-K", "10-Q")):
                continue
            out.append([u["end"], u["filed"], float(u["val"])])
        if out:
            return sorted(out, key=lambda x: (x[1], x[0]))
    return []


def fundamentals(symbols):
    tick = get("https://www.sec.gov/files/company_tickers.json") or {}
    cik = {v["ticker"].upper().replace("-", "."): int(v["cik_str"]) for v in tick.values()}
    out, miss = {}, []
    for i, s in enumerate(symbols):
        c = cik.get(s) or cik.get(s.replace(".", "-"))
        if not c:
            miss.append(s)
            continue
        js = get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c:010d}.json")
        time.sleep(0.12)  # SEC asks for at most 10 requests a second
        if not js:
            miss.append(s)
            continue
        f = js.get("facts", {})
        row = {k: series(f, v, True) for k, v in FLOW.items()}
        row.update({k: series(f, v, False) for k, v in STOCK.items()})
        sh = (f.get("dei", {}).get("EntityCommonStockSharesOutstanding") or {}).get("units", {}).get("shares", [])
        row["Shares"] = sorted(([u["end"], u["filed"], float(u["val"])] for u in sh if u.get("filed")),
                               key=lambda x: (x[1], x[0]))
        out[s] = row
        if (i + 1) % 50 == 0:
            print(f"  fundamentals {i + 1}/{len(symbols)}", flush=True)
    print(f"fundamentals for {len(out)} of {len(symbols)} stocks; missing: {', '.join(miss[:40])}")
    return out


def main():
    bars_path, out = sys.argv[1:3]
    with gzip.open(bars_path, "rt") as fh:
        syms = sorted(s for s in json.load(fh)["bars"] if s != "SPY")
    etf = etf_bars()
    for k, v in etf.items():
        print(f"{k}: {len(v)} days {v[0][0] if v else ''}..{v[-1][0] if v else ''}")
    data = {"etf_bars": etf, "fundamentals": fundamentals(syms)}
    with gzip.open(out, "wt") as fh:
        json.dump(data, fh, separators=(",", ":"))
    print(f"saved -> {out}")


if __name__ == "__main__":
    main()
