"""Read-only audit: dump every Alpaca Paper order, fill, position and the account since a start date."""
import json, os, sys, urllib.request, urllib.parse

BASE = "https://paper-api.alpaca.markets"
H = {"APCA-API-KEY-ID": os.environ["ALPACA_PAPER_KEY_ID"], "APCA-API-SECRET-KEY": os.environ["ALPACA_PAPER_SECRET_KEY"]}
START = sys.argv[1] if len(sys.argv) > 1 else "2026-12-06T00:00:00Z"

def get(path, **q):
    url = BASE + path + ("?" + urllib.parse.urlencode(q) if q else "")
    with urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=30) as r:
        return json.load(r)

acct = get("/v2/account")
print("ACCOUNT", json.dumps({k: acct.get(k) for k in ("status", "equity", "last_equity", "cash", "buying_power", "long_market_value", "created_at")}))
for p in get("/v2/positions"):
    print("POSITION", json.dumps({k: p.get(k) for k in ("symbol", "qty", "avg_entry_price", "market_value", "cost_basis", "unrealized_pl", "current_price")}))

orders, after = [], START
while True:
    batch = get("/v2/orders", status="all", after=after, direction="asc", limit=500, nested="true")
    if not batch:
        break
    new = [o for o in batch if o["id"] not in {x["id"] for x in orders}]
    if not new:
        break
    orders += new
    after = batch[-1]["submitted_at"]
    if len(batch) < 500:
        break
keys = ("client_order_id", "symbol", "side", "type", "order_class", "time_in_force", "qty", "notional", "limit_price",
        "stop_price", "status", "filled_qty", "filled_avg_price", "submitted_at", "filled_at", "canceled_at", "expired_at", "replaced_by")
def show(o, tag="ORDER"):
    print(tag, json.dumps({k: o.get(k) for k in keys if o.get(k) not in (None, "")}))
    for leg in o.get("legs") or []:
        show(leg, "  LEG")
for o in orders:
    show(o)
print("ORDER_COUNT", len(orders))

acts, token = [], None
while True:
    q = dict(activity_types="FILL", after=START, direction="asc", page_size=100)
    if token:
        q["page_token"] = token
    batch = get("/v2/account/activities", **q)
    if not batch:
        break
    acts += batch
    token = batch[-1]["id"]
    if len(batch) < 100:
        break
for a in acts:
    print("FILL", json.dumps({k: a.get(k) for k in ("transaction_time", "symbol", "side", "qty", "price", "type", "order_id")}))
for a in get("/v2/account/activities", activity_types="DIV,FEE,JNLC,CSD,CSW,INT", after=START):
    print("CASH_ACT", json.dumps(a))
hist = get("/v2/account/portfolio/history", period="1W", timeframe="1D")
print("HISTORY", json.dumps({"timestamp": hist.get("timestamp"), "equity": hist.get("equity"), "profit_loss": hist.get("profit_loss")}))
