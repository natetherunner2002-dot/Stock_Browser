"""Congress STOCK Act stock trades with filing dates, 2014..today, from the CapitolStockWatch open dataset
(CC BY 4.0, github.com/MichaelBMiner/capitol-stock-watch-open-data, data/by_ticker/*.json). The earlier study
only had congress_trades_latest.csv (2026 filings). Keeps stock purchases and sales with a ticker.

    python3 examples/fetch_congress_history.py runs/congress_history.json.gz [local_by_ticker_dir]
"""
import gzip
import json
import os
import string
import sys
import urllib.request

RAW = "https://raw.githubusercontent.com/MichaelBMiner/capitol-stock-watch-open-data/HEAD/data/by_ticker/{}.json"


def get(letter, local):
    if local:
        p = os.path.join(local, f"{letter}.json")
        if not os.path.exists(p):
            return {}
        with open(p) as fh:
            return json.load(fh)
    req = urllib.request.Request(RAW.format(letter), headers={"User-Agent": "stock-research-script"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except Exception as e:  # noqa: BLE001
        print(f"{letter}: {e}")
        return {}


def main():
    out = sys.argv[1]
    local = sys.argv[2] if len(sys.argv) > 2 else None
    rows, seen = [], set()
    for letter in list(string.ascii_uppercase) + ["OTHER"]:
        for tick, rs in get(letter, local).items():
            for r in rs:
                tt = (r.get("transaction_type") or "").lower()
                side = "buy" if tt.startswith("purchase") else "sell" if tt.startswith("sale") else None
                if side is None or r.get("security_type") != "stock":
                    continue
                if not r.get("filing_date") or not r.get("transaction_date"):
                    continue
                key = r.get("id") or (r.get("filer_id"), tick, r["transaction_date"], tt, r.get("amount_range_low"))
                if key in seen:
                    continue
                seen.add(key)
                rows.append({"sym": tick.strip().upper().replace(".", "-"), "who": r.get("filer_id") or r.get("filer_name"),
                             "party": r.get("party"), "chamber": r.get("chamber"), "side": side,
                             "traded": r["transaction_date"][:10], "filed": r["filing_date"][:10],
                             "amt": float(r.get("amount_range_low") or 0)})
    rows.sort(key=lambda r: (r["filed"], r["sym"]))
    meta = {"source": "CapitolStockWatch open data (CC BY 4.0), data/by_ticker", "rows": rows}
    with gzip.open(out, "wt") as fh:
        json.dump(meta, fh)
    print(f"{len(rows)} stock trades, filed {rows[0]['filed']}..{rows[-1]['filed']}")


if __name__ == "__main__":
    main()
