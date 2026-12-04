"""Turns fills (buys and sells) into tower lights.

One light = one position in one symbol for one agent: it opens white when the
position starts and turns green or red, by realized profit or loss, when the
position is back to zero. Used by the Alpaca bridge and the framework plug-ins.
"""
from towers_client import send

EPS = 1e-9


class PositionTracker:
    def __init__(self, emit=send):
        self.emit = emit
        self.state = {}  # (agent, symbol) -> dict(qty, avg, pnl, trade_id)

    def _st(self, agent, symbol):
        return self.state.setdefault((agent, symbol), {"qty": 0.0, "avg": 0.0, "pnl": 0.0, "trade_id": None})

    def _open(self, st, agent, symbol, trade_id, side):
        st["trade_id"] = str(trade_id)
        self.emit({"agent": agent, "id": st["trade_id"], "status": "open", "symbol": symbol, "side": side})

    def order_sent(self, agent, symbol, order_id, side):
        """An order was submitted. Lights a white light if it would open a new position."""
        st = self._st(agent, symbol)
        if abs(st["qty"]) < EPS and st["trade_id"] is None:
            self._open(st, agent, symbol, order_id, side.upper())

    def order_dead(self, agent, symbol, order_id):
        """An order was canceled, rejected or expired. Removes its light if nothing filled."""
        st = self._st(agent, symbol)
        if abs(st["qty"]) < EPS and st["trade_id"] == str(order_id):
            self.emit({"agent": agent, "id": st["trade_id"], "status": "canceled"})
            st["trade_id"] = None

    def fill(self, agent, symbol, order_id, side, qty, price):
        """Some shares traded. side: 'buy' or 'sell'. qty: positive share count of this fill."""
        qty, price = abs(float(qty)), float(price)
        if qty < EPS:
            return
        side = side.lower()
        q = qty if side == "buy" else -qty
        st = self._st(agent, symbol)
        if st["trade_id"] is None:
            self._open(st, agent, symbol, order_id, side.upper())
        if abs(st["qty"]) < EPS or (st["qty"] > 0) == (q > 0):
            # opening or adding: update the average entry price
            new_qty = st["qty"] + q
            st["avg"] = (st["avg"] * abs(st["qty"]) + price * qty) / abs(new_qty)
            st["qty"] = new_qty
            return
        # reducing: realize profit or loss on the shares closed
        closed = min(qty, abs(st["qty"]))
        direction = 1 if st["qty"] > 0 else -1
        st["pnl"] += (price - st["avg"]) * closed * direction
        st["qty"] -= direction * closed
        remainder = qty - closed
        if abs(st["qty"]) < EPS:
            self.emit({"agent": agent, "id": st["trade_id"], "status": "closed", "pnl": round(st["pnl"], 2)})
            st.update(qty=0.0, avg=0.0, pnl=0.0, trade_id=None)
            if remainder > EPS:  # the order flipped the position: that starts a new trade
                self._open(st, agent, symbol, f"{order_id}-flip", side.upper())
                st["qty"] = remainder if q > 0 else -remainder
                st["avg"] = price

    def close_all(self, agent, prices):
        """Close every open position of an agent at the given prices {symbol: price} (e.g. episode end)."""
        for (a, symbol), st in list(self.state.items()):
            if a != agent or st["trade_id"] is None:
                continue
            if abs(st["qty"]) < EPS:
                self.order_dead(agent, symbol, st["trade_id"])
            elif symbol in prices:
                side = "sell" if st["qty"] > 0 else "buy"
                self.fill(agent, symbol, st["trade_id"] + "-end", side, abs(st["qty"]), prices[symbol])
