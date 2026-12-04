"""Show your Alpaca trades on the Agent Towers app.

Runs beside your agents and listens to your Alpaca account's live order updates,
so your agent code does not need any changes except naming its orders.

How it knows which agent made a trade:
    Give every order a client_order_id that starts with the agent's name and a dash, e.g.
        MarketOrderRequest(symbol="AAPL", qty=1, side=OrderSide.BUY,
                           time_in_force=TimeInForce.DAY,
                           client_order_id=f"alpha-{uuid.uuid4().hex[:12]}")
    Orders without a dash go on an "unnamed" tower.

What counts as one trade (one light):
    A position in a symbol, from the order that opens it until it is back to zero shares.
    White when the opening order is sent, green or red when the position is closed,
    using the realized profit or loss. Opening orders that are canceled or rejected
    remove their light.

Setup:
    pip install alpaca-py
    set ALPACA_API_KEY and ALPACA_SECRET_KEY (paper trading keys from alpaca.markets)
    python alpaca_bridge.py            # paper account (default)
    python alpaca_bridge.py --live     # live account
"""
import os
import sys

from towers_tracking import PositionTracker


def agent_of(client_order_id):
    """Agent name = the client_order_id up to its first dash ("alpha-3f9c..." -> "alpha")."""
    cid = client_order_id or ""
    return cid.split("-", 1)[0] if "-" in cid else "unnamed"


def handle_update(tracker, event, order_id, client_order_id, symbol, side, price=None, qty=None):
    agent = agent_of(client_order_id)
    if event in ("new", "accepted", "pending_new"):
        tracker.order_sent(agent, symbol, order_id, side)
    elif event in ("fill", "partial_fill") and qty:
        tracker.fill(agent, symbol, order_id, side, qty, price)
    elif event in ("canceled", "rejected", "expired"):
        tracker.order_dead(agent, symbol, order_id)


def main():
    from alpaca.trading.stream import TradingStream

    key, secret = os.environ.get("ALPACA_API_KEY"), os.environ.get("ALPACA_SECRET_KEY")
    if not key or not secret:
        sys.exit("Set ALPACA_API_KEY and ALPACA_SECRET_KEY first.")
    paper = "--live" not in sys.argv
    tracker = PositionTracker()

    async def handle(update):
        o = update.order
        handle_update(
            tracker,
            event=str(getattr(update.event, "value", update.event)),
            order_id=str(o.id),
            client_order_id=o.client_order_id,
            symbol=o.symbol,
            side=str(getattr(o.side, "value", o.side)),
            price=update.price,
            qty=update.qty,
        )

    stream = TradingStream(key, secret, paper=paper)
    stream.subscribe_trade_updates(handle)
    print(f"Watching Alpaca {'paper' if paper else 'LIVE'} account. Ctrl+C to stop.")
    stream.run()


if __name__ == "__main__":
    main()
