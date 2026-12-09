"""Download 3-minute regular-session bars (9:30-16:00 New York) from Alpaca (read-only, free SIP history) into
one compressed .npz file for the VWAP + EMA9 study.

    python3 examples/fetch_intraday.py --start 2022-09-01 --out runs/intraday.npz SPY QQQ AAPL ...
"""
import argparse
import os
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np  # noqa: E402

from predictors.market_data import AlpacaData  # noqa: E402

NY = ZoneInfo("America/New_York")


def fetch(data, sym, start, end, tf="3Min"):
    params = {"symbols": sym, "timeframe": tf, "start": start, "end": end, "adjustment": "all",
              "feed": data.feed, "limit": 10000}
    rows = []
    while True:
        page = data._get(params)
        for b in (page.get("bars") or {}).get(sym, []):
            t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(NY)
            m = t.hour * 60 + t.minute
            if 570 <= m < 960:
                rows.append((t.date().toordinal(), (m - 570) // 3, b["o"], b["h"], b["l"], b["c"], b["v"]))
        tok = page.get("next_page_token")
        if not tok:
            break
        params["page_token"] = tok
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--start", default="2022-09-01")
    ap.add_argument("--feed", default="sip")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    data = AlpacaData(feed=a.feed)
    end = (datetime.now(timezone.utc) - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = datetime.now(NY).date().toordinal()
    arrs, syms, offs = [], [], [0]
    for s in a.symbols:
        rows = fetch(data, s, a.start + "T00:00:00Z", end)
        rows = [r for r in rows if r[0] < today]  # finished sessions only
        if not rows:
            print(f"  {s}: no bars, skipped", flush=True)
            continue
        arr = np.array(rows, dtype=np.float64)
        arrs.append(arr)
        syms.append(s)
        offs.append(offs[-1] + len(arr))
        print(f"  {s}: {len(arr)} bars, {date.fromordinal(int(arr[0,0]))} .. {date.fromordinal(int(arr[-1,0]))}",
              flush=True)
    np.savez_compressed(a.out, syms=np.array(syms), offs=np.array(offs), bars=np.concatenate(arrs))


if __name__ == "__main__":
    main()
