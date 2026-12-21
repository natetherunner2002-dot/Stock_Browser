"""Paper scoreboard: Taylor's Alpaca Paper book vs SPY since a fixed baseline close.

Taylor trades a $TAYLOR_BUDGET_USD book inside a bigger paper account (idle money sits in SPY), so the book's
return is the account's equity change since the baseline divided by the budget. SPY's return uses daily closes.
Reads only (no orders). Writes scoreboard/<date>.json and scoreboard/latest.json under --out."""

import argparse
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
PAPER = "https://paper-api.alpaca.markets/v2"
DATA = "https://data.alpaca.markets/v2"


def get(base, path):
    req = Request(base + path, headers={"APCA-API-KEY-ID": os.environ["ALPACA_PAPER_KEY_ID"],
                                        "APCA-API-SECRET-KEY": os.environ["ALPACA_PAPER_SECRET_KEY"]})
    with urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def spy_closes(start, end):
    for feed in ("sip", "iex"):
        try:
            q = urlencode({"timeframe": "1Day", "start": start.isoformat(), "end": min(datetime.combine(end + timedelta(days=1), datetime.min.time(), NY),
                                                           datetime.now(NY) - timedelta(minutes=16)).isoformat(),
                           "feed": feed, "adjustment": "all", "limit": 1000})
            bars = get(DATA, "/stocks/SPY/bars?" + q).get("bars") or []
            if bars:
                return {datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(NY).date().isoformat(): b["c"]
                        for b in bars}, feed
        except Exception as e:  # SIP can refuse the last 15 minutes on the free plan
            print(f"SPY bars via {feed} failed: {e}")
    raise SystemExit("No SPY bars.")


def closes_on(symbol, day):
    for feed in ("sip", "iex"):
        try:
            q = urlencode({"timeframe": "1Day", "start": day.isoformat(), "feed": feed, "adjustment": "raw",
                           "end": (datetime.now(NY) - timedelta(minutes=16)).isoformat(), "limit": 5})
            for b in get(DATA, f"/stocks/{symbol}/bars?" + q).get("bars") or []:
                if datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(NY).date() == day:
                    return b["c"]
        except Exception as e:
            print(f"{symbol} bars via {feed} failed: {e}")
    return None


def equity_by_day(start):
    q = urlencode({"timeframe": "1D", "start": start.isoformat(), "intraday_reporting": "market_hours"})
    h = get(PAPER, "/account/portfolio/history?" + q)
    return {datetime.fromtimestamp(t, NY).date().isoformat(): e for t, e in zip(h["timestamp"], h["equity"]) if e}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", default="2026-12-09")
    ap.add_argument("--budget", type=float, default=float(os.environ.get("TAYLOR_BUDGET_USD") or 1500))
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    base = date.fromisoformat(a.baseline)
    today = datetime.now(NY).date()
    acct = get(PAPER, "/account")
    eq_hist = equity_by_day(base - timedelta(days=7))
    spy, feed = spy_closes(base - timedelta(days=7), today)
    b = a.baseline
    if b not in spy:
        raise SystemExit(f"No SPY close for baseline {b}.")
    base_eq = eq_hist.get(b)
    if base_eq is None:  # the history may not hold the baseline day yet on that evening
        base_eq = float(acct["equity"]) if today.isoformat() == b else float(acct["last_equity"])
    # Today's equity priced at the official close (live equity after hours drifts with extended-hours quotes).
    today_eq, priced = float(acct["equity"]), "live"
    held = get(PAPER, "/positions")
    if not get(PAPER, "/clock").get("is_open"):
        try:
            closes = {p["symbol"]: closes_on(p["symbol"], today) for p in held}
            if all(c is not None for c in closes.values()):
                today_eq = float(acct["cash"]) + sum(float(p["qty"]) * closes[p["symbol"]] for p in held)
                priced = "close"
        except Exception as e:
            print(f"Close pricing failed, using live equity: {e}")
    days = sorted(d for d in spy if d >= b)
    rows = []
    for d in days:
        eq = today_eq if d == today.isoformat() else eq_hist.get(d)
        if eq is None:
            continue
        book = (eq - base_eq) / a.budget * 100
        s = (spy[d] / spy[b] - 1) * 100
        rows.append({"date": d, "equity": round(eq, 2), "book_pnl_usd": round(eq - base_eq, 2),
                     "book_pct": round(book, 3), "spy_close": spy[d], "spy_pct": round(s, 3),
                     "edge_pct": round(book - s, 3)})
    positions = [{"symbol": p["symbol"], "qty": p["qty"], "value": float(p["market_value"]),
                  "unrealized_pl": float(p["unrealized_pl"]), "change_today_pct": round(float(p["change_today"]) * 100, 2)}
                 for p in held]
    since = datetime.combine(base, datetime.min.time(), NY) + timedelta(hours=16)
    q = urlencode({"status": "all", "after": since.isoformat(), "limit": 500, "direction": "asc"})
    fills = [{"symbol": o["symbol"], "side": o["side"], "qty": o["filled_qty"], "price": o["filled_avg_price"],
              "at": o["filled_at"], "id": o["client_order_id"]}
             for o in get(PAPER, "/orders?" + q) if o.get("filled_at")]
    open_orders = [{"symbol": o["symbol"], "side": o["side"], "type": o["type"], "qty": o["qty"],
                    "stop_price": o.get("stop_price"), "tif": o["time_in_force"], "status": o["status"],
                    "id": o["client_order_id"], "created_at": o["created_at"]}
                   for o in get(PAPER, "/orders?status=open&limit=100")]
    recent = [{"symbol": o["symbol"], "type": o["type"], "status": o["status"], "tif": o["time_in_force"],
               "id": o["client_order_id"], "created_at": o["created_at"]}
              for o in get(PAPER, "/orders?" + urlencode({"status": "all", "limit": 20, "direction": "desc"}))]
    out = {"open_orders": open_orders, "recent_orders": recent, "generated_at": datetime.now(NY).isoformat(timespec="seconds"), "baseline": b, "baseline_equity": base_eq,
           "budget_usd": a.budget, "spy_feed": feed, "account_equity": float(acct["equity"]), "today_priced_at": priced, "days": rows,
           "positions": positions, "fills_since_baseline": fills}
    a.out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(out, indent=2)
    (a.out / f"{today.isoformat()}.json").write_text(text)
    (a.out / "latest.json").write_text(text)
    print(text)
    if rows:
        r = rows[-1]
        print(f"\nSCOREBOARD {r['date']}: Taylor book {r['book_pct']:+.2f}% (${r['book_pnl_usd']:+.2f}) "
              f"vs SPY {r['spy_pct']:+.2f}% -> edge {r['edge_pct']:+.2f} pts")


if __name__ == "__main__":
    main()
