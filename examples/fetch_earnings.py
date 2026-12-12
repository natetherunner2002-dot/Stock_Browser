"""Free earnings history for our stock list: Nasdaq's public earnings calendar, one request per calendar day.

Each row: report date, time (before open / after close / not given), EPS actual, EPS forecast (consensus),
surprise %. Only symbols in the bars file are kept. No key, no orders, no AI. Runs on a GitHub runner
(the sandbox cannot reach api.nasdaq.com). It identifies itself honestly; if Nasdaq refuses that, the
fetch stops and we do not work around it.

    python3 examples/fetch_earnings.py --bars runs/bars.json.gz --start 2022-07-01 --end 2022-12-31 --out part1.json.gz
    python3 examples/fetch_earnings.py --merge runs/earnings.json.gz part1.json.gz part2.json.gz ...
Nasdaq answers slowly (~10 s a day), so the workflow fetches half-years in parallel jobs and merges them.
"""
import argparse
import gzip
import json
import sys
import time
import urllib.request
from datetime import date, timedelta

URL = "https://api.nasdaq.com/api/calendar/earnings?date={}"
HEADERS = {"User-Agent": "stock-browser-research/1.0 (free earnings-history study; one request per day)",
           "Accept": "application/json"}


def money(s):
    s = (s or "").replace("$", "").replace(",", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def num(s):
    try:
        return float(str(s).replace("%", "").replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def get(day, tries=4):
    for k in range(tries):
        try:
            req = urllib.request.Request(URL.format(day), headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            if k == tries - 1:
                print(f"{day}: giving up ({e})", flush=True)
                return None
            time.sleep(3 * (k + 1))


def merge(out, parts):
    rows, fails, starts, ends = [], 0, [], []
    for p in parts:
        with gzip.open(p, "rt") as fh:
            d = json.load(fh)
        rows += d["rows"]
        fails += d.get("failed_days", 0)
        starts.append(d["start"])
        ends.append(d["end"])
    rows.sort(key=lambda r: (r["date"], r["sym"]))
    print(f"merged {len(parts)} parts: {len(rows)} rows, {fails} failed days")
    with gzip.open(out, "wt") as fh:
        json.dump({"source": "api.nasdaq.com earnings calendar", "start": min(starts), "end": max(ends),
                   "failed_days": fails, "rows": rows}, fh)


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--merge":
        return merge(sys.argv[2], sys.argv[3:])
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", required=True)
    ap.add_argument("--start", default="2022-07-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    with gzip.open(a.bars, "rt") as fh:
        syms = set(json.load(fh)["bars"])
    rows, days, fails, shown = [], 0, 0, False
    d, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    while d <= end:
        if d.weekday() < 5:
            js = get(d.isoformat())
            days += 1
            if js is None:
                fails += 1
                if fails >= 10 and not rows:
                    raise SystemExit("Nasdaq refuses this runner")
            else:
                data = (js.get("data") or {})
                if not shown and data.get("rows"):
                    print("sample row:", json.dumps(data["rows"][0])[:400], flush=True)
                    shown = True
                for r in data.get("rows") or []:
                    sym = (r.get("symbol") or "").strip().upper().replace(".", "-").replace("/", "-")
                    if sym not in syms:
                        continue
                    rows.append({"sym": sym, "date": d.isoformat(), "time": r.get("time") or "",
                                 "eps": money(r.get("eps")), "forecast": money(r.get("epsForecast")),
                                 "surprise": num(r.get("surprise")), "n_est": num(r.get("noOfEsts")),
                                 "fq": r.get("fiscalQuarterEnding") or ""})
            if days % 20 == 0:
                print(f"{d}: {days} days, {len(rows)} rows, {fails} failed", flush=True)
            time.sleep(0.2)
        d += timedelta(days=1)
    print(f"done: {days} days, {len(rows)} rows for {len({r['sym'] for r in rows})} stocks, {fails} failed days")
    with gzip.open(a.out, "wt") as fh:
        json.dump({"source": "api.nasdaq.com earnings calendar", "start": a.start, "end": a.end,
                   "failed_days": fails, "rows": rows}, fh)


if __name__ == "__main__":
    main()
