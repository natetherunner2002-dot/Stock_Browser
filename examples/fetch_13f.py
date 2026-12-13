"""Quarterly 13F holdings of famous investors (billionaire stock pickers) from SEC EDGAR, free, no key.

13F-HR is filed within 45 days after each quarter end and lists the fund's US stock positions. We keep the
original filings (not amendments), sum each CUSIP's shares (puts/calls left out), and map CUSIPs to tickers
with OpenFIGI (free, no key, slow). Output: runs/f13.json.gz {"funds": {...}, "filings": [...]}.

    python3 examples/fetch_13f.py --out runs/f13.json.gz --since 2020-06-01
"""
import argparse
import gzip
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

UA = {"User-Agent": "StockResearch research-script@example.com", "Accept-Encoding": "identity"}

# Famous investors, chosen 2026-12-13 before any result: the 25 funds CapitolStockWatch tracks as "superinvestors".
# style "picker" = concentrated stock picker; "multi" = multi-strategy/quant (thousands of names, not a conviction signal).
FUNDS = {
    "0001067983": ("Warren Buffett", "Berkshire Hathaway", "picker"),
    "0001536411": ("Stanley Druckenmiller", "Duquesne Family Office", "picker"),
    "0001336528": ("Bill Ackman", "Pershing Square", "picker"),
    "0001649339": ("Michael Burry", "Scion", "picker"),
    "0001656456": ("David Tepper", "Appaloosa", "picker"),
    "0001135730": ("Philippe Laffont", "Coatue", "picker"),
    "0001167483": ("Chase Coleman", "Tiger Global", "picker"),
    "0001040273": ("Dan Loeb", "Third Point", "picker"),
    "0001079114": ("David Einhorn", "Greenlight", "picker"),
    "0001061768": ("Seth Klarman", "Baupost", "picker"),
    "0001103804": ("Andreas Halvorsen", "Viking Global", "picker"),
    "0001061165": ("Stephen Mandel", "Lone Pine", "picker"),
    "0001029160": ("George Soros", "Soros Fund Management", "picker"),
    "0000921669": ("Carl Icahn", "Icahn", "picker"),
    "0000813917": ("Bill Nygren", "Harris Associates", "picker"),
    "0001112520": ("Chuck Akre", "Akre Capital", "picker"),
    "0001418814": ("Mason Morfit", "ValueAct", "picker"),
    "0001647251": ("Chris Hohn", "TCI Fund", "picker"),
    "0001709323": ("Li Lu", "Himalaya Capital", "picker"),
    "0001697748": ("Cathie Wood", "ARK Investment", "picker"),
    "0001350694": ("Ray Dalio", "Bridgewater", "multi"),
    "0001423053": ("Ken Griffin", "Citadel Advisors", "multi"),
    "0001037389": ("Jim Simons", "Renaissance Technologies", "multi"),
    "0001603466": ("Steve Cohen", "Point72", "multi"),
    "0001273087": ("Israel Englander", "Millennium", "multi"),
}

_last = [0.0]


def get(url, tries=4):
    for k in range(tries):
        wait = 0.15 - (time.time() - _last[0])  # SEC asks for at most 10 requests a second
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404) and k >= 1:
                raise
            time.sleep(2 + 3 * k)
        except Exception:  # noqa: BLE001
            time.sleep(2 + 3 * k)
    raise RuntimeError(f"failed: {url}")


def filings_of(cik, since):
    d = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik}.json"))
    blocks = [d["filings"]["recent"]]
    for f in d["filings"].get("files", []):
        if f.get("filingTo", "9999") >= since:
            blocks.append(json.loads(get(f"https://data.sec.gov/submissions/{f['name']}")))
    out = []
    for b in blocks:
        for form, fd, acc, rd in zip(b["form"], b["filingDate"], b["accessionNumber"], b["reportDate"]):
            if form == "13F-HR" and fd >= since:
                out.append({"filed": fd, "acc": acc, "period": rd})
    return sorted(out, key=lambda x: x["filed"])


def strip(tag):
    return tag.split("}", 1)[-1]


def holdings(cik, acc):
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"
    idx = json.loads(get(base + "/index.json"))
    names = [x["name"] for x in idx["directory"]["item"]]
    xmls = [n for n in names if n.lower().endswith(".xml") and "primary_doc" not in n.lower()]
    if not xmls:
        return None
    root = ET.fromstring(get(f"{base}/{xmls[0]}"))
    pos = {}
    for it in root.iter():
        if strip(it.tag) != "infoTable":
            continue
        f = {}
        for ch in it.iter():
            t = strip(ch.tag)
            if ch.text and ch.text.strip():
                f[t] = ch.text.strip()
        if f.get("putCall") or f.get("sshPrnamtType", "SH") != "SH":
            continue
        cu = f.get("cusip", "").upper()
        if len(cu) < 8:
            continue
        p = pos.setdefault(cu, {"name": f.get("nameOfIssuer", ""), "shares": 0.0, "value": 0.0})
        p["shares"] += float(f.get("sshPrnamt", 0) or 0)
        p["value"] += float(f.get("value", 0) or 0)
    return pos


def figi(cusips):
    out = {}
    cus = sorted(cusips)
    for i in range(0, len(cus), 10):
        chunk = cus[i:i + 10]
        body = json.dumps([{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in chunk]).encode()
        for k in range(5):
            try:
                req = urllib.request.Request("https://api.openfigi.com/v3/mapping", data=body,
                                             headers={"Content-Type": "application/json", "User-Agent": UA["User-Agent"]})
                with urllib.request.urlopen(req, timeout=60) as r:
                    res = json.load(r)
                break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(20)
                    continue
                time.sleep(5)
        else:
            res = [{}] * len(chunk)
        for c, r in zip(chunk, res):
            data = [x for x in r.get("data", []) if x.get("marketSector") == "Equity"]
            com = [x for x in data if x.get("securityType") in ("Common Stock", "ADR", "REIT")] or data
            if com and com[0].get("ticker"):
                out[c] = com[0]["ticker"].upper().replace("/", "-").replace(".", "-")
        time.sleep(2.6)  # 25 requests a minute without a key
        if i % 500 == 0:
            print(f"figi {i}/{len(cus)}", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--since", default="2020-06-01")
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args()
    if a.probe:
        for u in ("https://data.sec.gov/submissions/CIK0001067983.json",
                  "https://www.sec.gov/Archives/edgar/data/1067983/000119312526463399/index.json"):
            try:
                print(u, len(get(u, tries=2)), "bytes OK")
            except Exception as e:  # noqa: BLE001
                print(u, "FAILED", e)
        return
    filings = []
    raw = a.out.replace(".json.gz", "_raw.json.gz")
    reused = os.path.exists(raw)
    if reused:
        with gzip.open(raw, "rt") as fh:
            filings = json.load(fh)["filings"]
        print(f"reusing {len(filings)} downloaded filings", flush=True)
    for cik, (who, fund, style) in FUNDS.items():
        if reused:
            break
        try:
            fl = filings_of(cik, a.since)
        except Exception as e:  # noqa: BLE001
            print(f"{who}: submissions failed {e}", flush=True)
            if not filings and cik == next(iter(FUNDS)):
                sys.exit("SEC refused this machine")
            continue
        n = 0
        for f in fl:
            try:
                pos = holdings(cik, f["acc"])
            except Exception as e:  # noqa: BLE001
                print(f"{who} {f['acc']}: {e}", flush=True)
                continue
            if pos:
                filings.append({"cik": cik, **f, "pos": pos})
                n += 1
        print(f"{who}: {n} filings", flush=True)
    raw = a.out.replace(".json.gz", "_raw.json.gz")
    with gzip.open(raw, "wt") as fh:  # saved before the slow mapping, so a timeout keeps the downloads
        json.dump({"filings": filings}, fh)
    # Only the stock pickers' CUSIPs are mapped (multi-strategy funds hold thousands of names and OpenFIGI
    # allows 25 requests a minute without a key); multi-strategy rows outside that set are dropped.
    cus = {c for f in filings if FUNDS[f["cik"]][2] == "picker" for c in f["pos"]}
    print(f"{len(filings)} filings, {len(cus)} picker CUSIPs; mapping to tickers", flush=True)
    tick = figi(cus)
    print(f"mapped {len(tick)} CUSIPs", flush=True)
    meta = {"source": "SEC EDGAR 13F-HR (originals), CUSIP->ticker via OpenFIGI",
            "funds": {k: {"who": v[0], "fund": v[1], "style": v[2]} for k, v in FUNDS.items()},
            "tickers": tick, "filings": filings}
    with gzip.open(a.out, "wt") as fh:
        json.dump(meta, fh)


if __name__ == "__main__":
    main()
