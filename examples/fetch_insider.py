"""Download company insider open-market BUYS (SEC Form 4, transaction code "P") for our stock list. Free, read-only.

    python3 examples/fetch_insider.py --bars runs/bars.json.gz --start 2021q3 --out runs/insider_buys.json.gz

Source 1: SEC's quarterly "Insider Transactions Data Sets" (every Form 3/4/5, flattened into TSV files):
          https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/YYYYqN_form345.zip
Source 2 (only if SEC refuses this machine, it has refused GitHub runners before): openinsider.com's screener,
          which republishes the same Form 4 purchases with the filing date and time.

Output {"source": ..., "buys": [{sym, filed, traded, who, owner_cik, rel, title, shares, value, own_after, acc}]}
One row per filing (a Form 4 can hold several purchase lines; they are summed). Only plain Form 4 (amendments
repeat earlier filings), only non-derivative common stock bought in the open market.
"""
import argparse
import csv
import gzip
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta

csv.field_size_limit(10_000_000)
UA = "Stock_Browser insider study (GitHub Actions; contact via github.com/natetherunner2002-dot) research@stock-browser.invalid"
MON = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def get(url, tries=4, binary=True):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (403, 404):
                return e.code
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(3 * (i + 1))
    print(f"  {url}: {last}", flush=True)
    return None


def iso(d):
    d = (d or "").strip()
    if not d:
        return ""
    if re.match(r"\d{4}-\d{2}-\d{2}", d):
        return d[:10]
    m = re.match(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", d)
    if m:
        return f"{m.group(3)}-{MON[m.group(2).upper()]:02d}-{int(m.group(1)):02d}"
    return ""


def num(x):
    try:
        return float((x or "").replace(",", "").replace("$", "").replace("+", ""))
    except ValueError:
        return 0.0


def quarters(start, end):
    y, q = int(start[:4]), int(start[-1])
    while (y, q) <= end:
        yield f"{y}q{q}"
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)


def tsv(zf, name):
    n = next((x for x in zf.namelist() if x.upper().endswith(name)), None)
    if not n:
        raise KeyError(f"{name} not in {zf.namelist()}")
    return csv.DictReader(io.TextIOWrapper(zf.open(n), encoding="utf-8", errors="replace"), delimiter="\t",
                          quoting=csv.QUOTE_NONE)


def from_sec(syms, start):
    today = date.today()
    out, got = [], []
    for qn in quarters(start, (today.year, (today.month - 1) // 3 + 1)):
        url = f"https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{qn}_form345.zip"
        raw = get(url)
        if raw == 403:
            print(f"SEC refused {qn} (HTTP 403)", flush=True)
            return None if not got else (out, got)
        if not isinstance(raw, bytes):
            print(f"  {qn}: not published yet ({raw})", flush=True)
            continue
        zf = zipfile.ZipFile(io.BytesIO(raw))
        subs = {}
        for r in tsv(zf, "SUBMISSION.TSV"):
            if r.get("DOCUMENT_TYPE") != "4":
                continue
            sym = (r.get("ISSUERTRADINGSYMBOL") or "").strip().upper().replace(".", "-")
            if sym in syms:
                subs[r["ACCESSION_NUMBER"]] = (sym, iso(r.get("FILING_DATE")))
        owners = {}
        for r in tsv(zf, "REPORTINGOWNER.TSV"):
            a = r["ACCESSION_NUMBER"]
            if a in subs and a not in owners:
                owners[a] = (r.get("RPTOWNERCIK", ""), r.get("RPTOWNERNAME", ""), r.get("RPTOWNER_RELATIONSHIP", ""),
                             r.get("RPTOWNER_TITLE", ""))
        agg = {}
        for r in tsv(zf, "NONDERIV_TRANS.TSV"):
            a = r["ACCESSION_NUMBER"]
            if a not in subs or (r.get("TRANS_CODE") or "").strip() != "P":
                continue
            if (r.get("TRANS_ACQUIRED_DISP_CD") or "A").strip() != "A":
                continue
            sh, px = num(r.get("TRANS_SHARES")), num(r.get("TRANS_PRICEPERSHARE"))
            g = agg.setdefault(a, {"shares": 0.0, "value": 0.0, "own_after": 0.0, "traded": "9999"})
            g["shares"] += sh
            g["value"] += sh * px
            g["own_after"] = max(g["own_after"], num(r.get("SHRS_OWND_FOLWNG_TRANS")))
            td = iso(r.get("TRANS_DATE"))
            if td:
                g["traded"] = min(g["traded"], td)
        n0 = len(out)
        for a, g in agg.items():
            sym, filed = subs[a]
            cik, name, rel, title = owners.get(a, ("", "", "", ""))
            out.append({"sym": sym, "filed": filed, "traded": g["traded"] if g["traded"] != "9999" else filed,
                        "who": name, "owner_cik": cik, "rel": rel, "title": title, "shares": round(g["shares"]),
                        "value": round(g["value"]), "own_after": round(g["own_after"]), "acc": a})
        got.append(qn)
        print(f"  {qn}: {len(out) - n0} purchase filings in our list", flush=True)
        time.sleep(0.5)
    return out, got


def from_openinsider(syms, start):
    """Monthly screener pages of open-market purchases (xp=1) by filing date; table class 'tinytable'."""
    y, q = int(start[:4]), int(start[-1])
    d = date(y, 3 * (q - 1) + 1, 1)
    out, got = [], []
    while d <= date.today():
        e = (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        page = 1
        while True:
            rng = f"{d:%m/%d/%Y}+-+{e:%m/%d/%Y}"
            url = (f"http://openinsider.com/screener?s=&o=&pl=&ph=&ll=&lh=&fd=-1&fdr={rng.replace('/', '%2F')}&td=0&tdr="
                   f"&xp=1&vl=&vh=&ocl=&och=&sic1=-1&sicl=100&sich=9999&grp=0&sortcol=0&cnt=5000&page={page}")
            raw = get(url)
            if not isinstance(raw, bytes):
                print(f"openinsider {d:%Y-%m} failed ({raw})", flush=True)
                return (out, got) if got else None
            html = raw.decode("utf-8", "replace")
            if not got and page == 1:
                i = html.find("<table", html.find("tinytable", html.find("</style>")))
                print(f"  debug: {len(html)} bytes, tinytable at {i}: {html[max(0, i - 200):i + 1500]!r}", flush=True)
            mt = re.search(r"<table[^>]*tinytable[^>]*>(.*?)</table>", html, re.S | re.I)
            rows = re.findall(r"<tr[^>]*>(.*?)</tr>", mt.group(1), re.S | re.I) if mt else []
            n = 0
            if not got and page == 1:
                print(f"  debug: {len(rows)} table rows; first: {rows[1][:600] if len(rows) > 1 else None!r}", flush=True)
            for tr in rows:
                cells = [re.sub(r"<[^>]+>", "", c).replace("&nbsp;", " ").strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
                if len(cells) < 13:
                    continue
                # X, Filing Date, Trade Date, Ticker, Company, Insider Name, Title, Trade Type, Price, Qty, Owned, dOwn, Value
                # the ticker link carries a chart tooltip with a nested <img ...>, so keep the text after the last ">"
                sym = cells[3].split(">")[-1].strip().upper().replace(".", "-")
                n += 1
                if sym not in syms or not cells[7].startswith("P"):
                    continue
                title = cells[6]
                ck = re.search(r'href="/insider/[^"]*/(\d+)"', tr)
                rel = ",".join(k for k, pat in (("Director", r"\bDir\b"), ("TenPercentOwner", r"10%"),
                                                 ("Officer", r"CEO|CFO|COO|Pres|VP|Chief|GC|Officer|Treas|Sec\b|CAO|CTO")) if re.search(pat, title))
                out.append({"sym": sym, "filed": cells[1][:10], "filed_time": cells[1][11:16], "traded": cells[2][:10],
                            "who": cells[5], "owner_cik": ck.group(1) if ck else cells[5], "rel": rel, "title": title,
                            "shares": round(num(cells[9])), "value": round(num(cells[12])), "own_after": round(num(cells[10])),
                            "acc": ""})
            if len(rows) < 5000:
                break
            page += 1
        got.append(f"{d:%Y-%m}")
        print(f"  openinsider {d:%Y-%m}: {len(out)} so far", flush=True)
        d = e + timedelta(days=1)
        time.sleep(1.0)
    return out, got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", required=True)
    ap.add_argument("--start", default="2021q3")
    ap.add_argument("--out", required=True)
    ap.add_argument("--source", default="auto", choices=["auto", "sec", "openinsider"])
    a = ap.parse_args()
    with gzip.open(a.bars, "rt") as fh:
        bars = json.load(fh)
    syms = set((bars.get("bars") or bars).keys()) if isinstance(bars, dict) else set()
    syms = {s.upper().replace(".", "-") for s in syms}
    print(f"{len(syms)} stocks in our list")
    res, src = None, None
    if a.source in ("auto", "sec"):
        res, src = from_sec(syms, a.start), "sec"
    if res is None and a.source in ("auto", "openinsider"):
        res, src = from_openinsider(syms, a.start), "openinsider"
    if res is None:
        raise SystemExit("no insider data source reachable")
    buys, got = res
    if not buys:
        raise SystemExit(f"{src}: 0 purchase filings parsed; not saving")
    print(f"{src}: {len(buys)} purchase filings, periods {got[0]}..{got[-1]}")
    with gzip.open(a.out, "wt") as fh:
        json.dump({"source": src, "periods": got, "fetched": datetime.utcnow().isoformat(timespec="seconds"),
                   "buys": buys}, fh)


if __name__ == "__main__":
    main()
