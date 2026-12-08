"""Download dated events for the signal lab (predictors/signal_lab.py): earnings dates from SEC EDGAR
and headlines from Alpaca news. Free, read-only.

    python3 examples/fetch_events.py earnings --bars runs/bars.json.gz --out runs/earnings.json.gz
    python3 examples/fetch_events.py news --bars runs/bars.json.gz --years 2 --out runs/news.json.gz

earnings: every 8-K with item 2.02 ("Results of Operations and Financial Condition", i.e. an earnings
          release) for each stock, with the time the SEC accepted it. SEC's acceptanceDateTime is US
          Eastern wall time even though it ends in "Z". Output {"earnings": {SYM: ["YYYY-MM-DDTHH:MM:SS", ...]}}.
news:     Alpaca/Benzinga headlines (no article bodies), compact: {"news": [[created_utc, headline, [syms]], ...]}.

The sandbox proxy blocks both hosts. SEC EDGAR also refuses GitHub runners (HTTP 403), so the "Signal data"
workflow only downloads news; earnings dates come from the headlines (predictors/signals.py).
"""
import argparse
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

SEC_UA = "Stock_Browser signal research (github actions) noreply@github.com"


def sec_get(url, tries=5):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": SEC_UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                time.sleep(0.13)  # SEC asks for at most 10 requests a second
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            print(f"  {url}: HTTP {e.code} {e.read()[:200]!r}", flush=True)
            time.sleep(2 * (i + 1))
        except urllib.error.URLError as e:
            print(f"  {url}: {e.reason}", flush=True)
            time.sleep(2 * (i + 1))
    return None


def _earnings_rows(block):
    out = []
    forms, items, acc = block.get("form") or [], block.get("items") or [], block.get("acceptanceDateTime") or []
    for f, it, a in zip(forms, items, acc):
        if f in ("8-K", "8-K/A") and "2.02" in (it or "").split(","):
            if f == "8-K/A":
                continue  # amendments repeat an earlier release
            out.append(a[:19])
    return out


def earnings(symbols, since="2019-01-01"):
    tickers = sec_get("https://www.sec.gov/files/company_tickers.json") or {}
    if not tickers:
        raise SystemExit("SEC ticker list unreachable (see the errors above)")
    cik = {}
    for row in tickers.values():
        cik.setdefault(row["ticker"].upper(), int(row["cik_str"]))
    out, missing = {}, []
    for n, sym in enumerate(symbols, 1):
        c = cik.get(sym.upper()) or cik.get(sym.upper().replace(".", "-"))
        if not c:
            missing.append(sym)
            continue
        sub = sec_get(f"https://data.sec.gov/submissions/CIK{c:010d}.json")
        if not sub:
            missing.append(sym)
            continue
        rows = _earnings_rows(sub.get("filings", {}).get("recent", {}))
        for f in sub.get("filings", {}).get("files", []) or []:
            if (f.get("filingTo") or "9999") < since:
                continue
            more = sec_get(f"https://data.sec.gov/submissions/{f['name']}")
            if more:
                rows += _earnings_rows(more)
        out[sym] = sorted({r for r in rows if r >= since})
        if n % 50 == 0:
            print(f"  earnings {n}/{len(symbols)}", flush=True)
    print(f"earnings: {len(out)} stocks, {sum(map(len, out.values()))} releases; no CIK/filings: {missing}")
    return {"earnings": out, "missing": missing, "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def news(symbols, years, minutes):
    from predictors.market_data import AlpacaData
    data = AlpacaData(feed="sip")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=int(365.25 * years))
    seen, rows, t0 = set(), [], time.time()
    # month by month, 100 symbols per request, all pages
    cur = start
    while cur < end and time.time() - t0 < minutes * 60:
        nxt = min(cur + timedelta(days=30), end)
        for i in range(0, len(symbols), 100):
            arts = data.news(symbols[i:i + 100], cur, nxt, max_pages=400)
            for a in arts:
                if a.get("id") in seen:
                    continue
                seen.add(a.get("id"))
                rows.append([a.get("created_at", "")[:19], (a.get("headline") or "")[:200], a.get("symbols") or []])
        print(f"  news through {nxt:%Y-%m-%d}: {len(rows)} headlines ({(time.time() - t0) / 60:.0f} min)", flush=True)
        cur = nxt
    rows.sort()
    return {"news": rows, "from": start.isoformat(timespec="seconds"), "to": cur.isoformat(timespec="seconds"),
            "complete": cur >= end, "fetched_utc": end.isoformat(timespec="seconds")}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("kind", choices=["earnings", "news"])
    ap.add_argument("--bars", required=True, help="bars.json.gz from fetch_bars.py (gives the stock list)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--years", type=float, default=2.0, help="news: how far back (default 2 years)")
    ap.add_argument("--minutes", type=float, default=80, help="news: stop after this long (default 80)")
    a = ap.parse_args()
    with gzip.open(a.bars, "rt") as f:
        symbols = sorted(s for s in json.load(f)["bars"] if s != "SPY")
    res = earnings(symbols) if a.kind == "earnings" else news(symbols, a.years, a.minutes)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with gzip.open(a.out, "wt") as f:
        json.dump(res, f, separators=(",", ":"))


if __name__ == "__main__":
    main()
