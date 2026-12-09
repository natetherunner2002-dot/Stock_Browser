"""Download FINRA's twice-monthly short interest (free, no key) for the stocks in a bars file.

    python3 examples/fetch_short_interest.py --bars runs/bars.json.gz --start 2021-06-01 --out runs/short_interest.json.gz

Source: https://cdn.finra.org/equity/otcmarket/biweekly/shrtYYYYMMDD.csv (pipe-delimited, all US equities,
one file per settlement date; a date with no file answers 403/404). Settlement dates fall around the 15th and
the end of each month, so every business day near those is tried. FINRA publishes each file about 7-8
business days after the settlement date; the study treats a file as known only 10 trading days after it.
"""
import argparse, csv, gzip, io, json, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

URL = "https://cdn.finra.org/equity/otcmarket/biweekly/shrt{}.csv"


def candidates(start, end):
    d, out = start, []
    while d <= end:
        if d.weekday() < 5 and (10 <= d.day <= 18 or d.day >= 25 or d.day <= 2):
            out.append(d)
        d += timedelta(days=1)
    return out


def get(d):
    url = URL.format(d.strftime("%Y%m%d"))
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (research script)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return d, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return d, None
            time.sleep(2 + attempt * 3)
        except Exception:
            time.sleep(2 + attempt * 3)
    return d, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", required=True)
    ap.add_argument("--start", default="2021-06-01")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    with gzip.open(a.bars, "rt") as f:
        syms = set(json.load(f)["bars"])
    days = candidates(date.fromisoformat(a.start), date.today())
    print(f"trying {len(days)} candidate dates", flush=True)
    rows, header_shown, found = {}, False, []
    with ThreadPoolExecutor(8) as ex:
        for d, text in ex.map(get, days):
            if not text:
                continue
            rd = csv.reader(io.StringIO(text), delimiter="|")
            head = next(rd, None)
            if not head:
                continue
            if not header_shown:
                print("columns:", head, flush=True); header_shown = True
            col = {h: i for i, h in enumerate(head)}
            def pick(*names):
                for n in names:
                    for h, i in col.items():
                        if h.lower() == n.lower():
                            return i
                return None
            i_sym = pick("symbolCode", "issueSymbolIdentifier", "Symbol")
            i_set = pick("settlementDate", "Settlement Date")
            i_cur = pick("currentShortPositionQuantity", "currentShortShareNumber", "Current Short")
            i_prev = pick("previousShortPositionQuantity", "previousShortShareNumber")
            i_adv = pick("averageDailyVolumeQuantity", "averageShortShareNumber")
            i_dtc = pick("daysToCoverQuantity", "daysToCoverNumber")
            n = 0
            for r in rd:
                if i_sym is None or len(r) <= i_sym:
                    continue
                s = r[i_sym].strip().replace(".", "-") if r[i_sym].strip() not in syms else r[i_sym].strip()
                if s not in syms:
                    s2 = r[i_sym].strip().replace("-", ".")
                    if s2 not in syms:
                        continue
                    s = s2
                def num(i):
                    try:
                        return float(r[i]) if i is not None and r[i] != "" else None
                    except ValueError:
                        return None
                rows.setdefault(s, []).append([d.isoformat(), num(i_cur), num(i_prev), num(i_adv), num(i_dtc)])
                n += 1
            found.append((d.isoformat(), n))
            print(d, "rows for our stocks:", n, flush=True)
    for s in rows:
        rows[s].sort()
    print(f"files found: {len(found)}; stocks covered: {len(rows)} of {len(syms)}")
    with gzip.open(a.out, "wt") as f:
        json.dump({"source": URL, "fields": ["settlement", "short_shares", "prev_short_shares", "avg_daily_volume", "days_to_cover"],
                   "files": found, "rows": rows}, f)
    if not found:
        sys.exit("no short interest files could be downloaded")


if __name__ == "__main__":
    main()
