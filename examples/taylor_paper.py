"""Preview or manually submit/close a Taylor-approved order on Alpaca Paper."""

import argparse
import hashlib
import json
import os
import re
from datetime import datetime
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

PAPER_URL = "https://paper-api.alpaca.markets/v2"
NY = ZoneInfo("America/New_York")


class PaperError(RuntimeError):
    pass


class ShortUnavailable(PaperError):
    """The broker won't lend this stock (or the account can't short): skip the trade, nothing is wrong."""


class PaperAlpaca:
    def request(self, path, payload=None, *, allow_missing=False, method=None):
        key = os.environ.get("ALPACA_PAPER_KEY_ID")
        secret = os.environ.get("ALPACA_PAPER_SECRET_KEY")
        if not key or not secret:
            raise PaperError("Set ALPACA_PAPER_KEY_ID and ALPACA_PAPER_SECRET_KEY.")
        req = Request(PAPER_URL + path, data=None if payload is None else json.dumps(payload).encode(), method=method,
                      headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
                               "Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=20) as response:
                body = response.read()
                return json.loads(body) if body else None
        except HTTPError as error:
            if error.code == 404 and allow_missing:
                return None
            raise PaperError(f"Alpaca Paper returned HTTP {error.code}. Check the order before retrying.") from error
        except (URLError, TimeoutError) as error:
            raise PaperError("Alpaca Paper did not confirm the request. Check the order before retrying.") from error


MAX_HOLD_DAYS = 10


def approved(record):
    """Who approved the trade, checked against the record itself (council.py sets trade["approved_by"]):
    vote = two yes votes; gap_and_go_rule = a gap-and-go with the setup rules on; patrick_breakout = a breakout
    with Patrick's yes; starter = a small position no bigger than the round's starter_usd; weighted_vote = more than
    half of the voters' weight said yes, with the weights saved in the round; proven_setup = a setup whose saved
    weight is above 1; short_rule = the bear-market short with shorts turned on (plan() checks the rest)."""
    trade, votes, rules = record["trade"], record.get("votes", {}), record.get("rules", {})
    kind = trade.get("approved_by", "vote")
    yes = sum(votes.get(agent, {}).get("vote") == "yes" for agent in ("Patrick", "Matthew", "Clayton"))
    hold = trade.get("hold_days", 1)
    if not isinstance(hold, int) or not 1 <= hold <= MAX_HOLD_DAYS:
        raise PaperError(f"Hold days must be a whole number from 1 to {MAX_HOLD_DAYS}.")
    if kind == "vote":
        ok = yes >= 2
    elif kind == "gap_and_go_rule":
        ok = rules.get("setup_rules") is True and trade.get("setup") == "gap_and_go"
    elif kind == "patrick_breakout":
        ok = (rules.get("setup_rules") is True and trade.get("setup") == "breakout"
              and votes.get("Patrick", {}).get("vote") == "yes")
    elif kind == "weighted_vote":
        weights = {a: float((record.get("vote_weights") or {}).get(a, 1)) for a in ("Patrick", "Matthew", "Clayton")}
        ok = (bool(record.get("vote_weights")) and all(0 <= w <= 1.5 for w in weights.values())
              and sum(w for a, w in weights.items() if votes.get(a, {}).get("vote") == "yes") > sum(weights.values()) / 2)
    elif kind == "proven_setup":
        ok = (rules.get("setup_rules") is True and trade.get("setup") in ("gap_and_go", "breakout")
              and 1 < float((record.get("setup_weights") or {}).get(trade["setup"], 1)) <= 1.5)
    elif kind == "short_rule":
        ok = (rules.get("setup_rules") is True and trade.get("setup") == "breakdown_short" and trade["side"] == "SELL"
              and trade.get("hold_days", 1) == 1)
    elif kind in ("starter", "claude"):
        cap = Decimal(str(rules.get("starter_usd", 0)))
        ok = cap > 0 and Decimal(str(trade["qty"])) * Decimal(str(trade["entry_usd"])) <= cap + Decimal("0.01")
    else:
        ok = False
    # Claude's final call (predictors/coach.py): nothing trades over a no_go, and kind "claude" needs a saved go.
    final = (record.get("ruling") or {}).get("ruling")
    ok = ok and final != "no_go" and (kind != "claude" or final == "go")
    if not ok:
        raise PaperError("The trade needs at least two yes votes." if kind == "vote" else
                         f"The trade's approval ({kind}) does not match the round's record.")
    return kind


def is_short(record):
    return record["trade"]["side"] == "SELL"


def check_short(record):
    """A short is only for a bear market, in whole shares, for one session, under the short limit, with a stop."""
    trade, rules = record["trade"], record.get("rules", {})
    if rules.get("shorts") is not True or record.get("regime") != "bear":
        raise PaperError("Shorts are only placed with shorts turned on, in a bear market.")
    qty, stop = Decimal(str(trade["qty"])), Decimal(str(trade.get("stop_loss_pct", 0)))
    if trade.get("hold_days", 1) != 1 or qty % 1:
        raise PaperError("A short must be whole shares held for one session.")
    if not 0 < stop <= Decimal(str(rules.get("stop_loss_pct", 0))):
        raise PaperError("A short needs a stop no wider than Taylor's stop rule.")
    if qty * Decimal(str(trade["entry_usd"])) > Decimal(str(rules.get("short_max_usd", 0))):
        raise PaperError("The short would exceed Taylor's short limit.")


def plan(record):
    if record.get("status") != "pending" or record.get("passed") is not True:
        raise PaperError("Use a pending round with a passed council vote.")
    trade = record.get("trade")
    checks = record.get("risk_checks")
    votes = record.get("votes", {})
    if not trade or not checks or any(ok is not True for _, ok in checks):
        raise PaperError("Taylor must have approved the trade and passed all risk checks.")
    approved(record)
    symbol = trade["symbol"]
    if trade["side"] not in ("BUY", "SELL") or not re.fullmatch(r"[A-Z][A-Z.]{0,9}", symbol):
        raise PaperError("This pilot supports US stock buys and shorts only.")
    short = is_short(record)
    if short:
        check_short(record)
    quantity = Decimal(str(trade["qty"]))
    # Setup trades were tested entering at the next open, so their limit sits a little above the last close
    # (limit_slack_pct, at most 5%); a limit at the close never fills when the stock gaps up again.
    slack = Decimal(str(trade.get("limit_slack_pct", 0)))
    if not 0 <= slack <= 5:
        raise PaperError("The limit slack must be from 0% to 5%.")
    # A short's limit sits below the last close instead: the lowest price it may be sold at.
    entry_usd = Decimal(str(trade["entry_usd"]))
    limit = (entry_usd * (1 + (-slack if short else slack) / 100)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    # Hard ceiling set by the workflow (TAYLOR_MAX_POSITION_USD, default $100), never above the round's own rule.
    ceiling = Decimal(os.environ.get("TAYLOR_MAX_POSITION_USD", "").strip() or "100")
    cap = min(ceiling, Decimal(str(record["rules"]["max_position_usd"])))
    if not all(n.is_finite() for n in (quantity, limit, cap)) or min(quantity, limit, cap) <= 0:
        raise PaperError("The approved quantity, limit price, and position cap must be positive.")
    if quantity * max(limit, entry_usd if short else limit) > cap:
        raise PaperError("The limit order would exceed Taylor's position cap.")
    suffix = hashlib.sha256(record["run_id"].encode()).hexdigest()[:24]
    # "-buy" marks the entry order of every Taylor trade, a short's opening sale included: the stop, exit and daily
    # checks all find an order's family by that ending.
    return {"symbol": symbol, "qty": str(quantity), "limit_price": str(limit), "side": "sell" if short else "buy",
            "type": "limit", "time_in_force": "day", "client_order_id": f"taylor-{suffix}-buy"}


def order_by_id(api, order_id):
    path = "/orders:by_client_order_id?" + urlencode({"client_order_id": order_id})
    return api.request(path, allow_missing=True)


def no_open_orders(api, symbol):
    args = urlencode({"status": "open", "symbols": symbol, "limit": 1})
    if api.request("/orders?" + args):
        raise PaperError("An open order already exists for this symbol.")


def execute(api, record, action, *, now=None):
    entry = plan(record)
    symbol = entry["symbol"]
    entry_id = entry["client_order_id"]
    if action == "exit" and is_short(record):
        raise PaperError("Shorts are closed by the paper pilot (examples/taylor_auto.py).")
    order_id = entry_id if action == "enter" else entry_id.removesuffix("-buy") + "-exit"
    existing = order_by_id(api, order_id)
    if existing:
        return existing
    account = api.request("/account")
    if account.get("status") != "ACTIVE" or account.get("trading_blocked") is not False:
        raise PaperError("The paper account is inactive or blocked from trading.")
    clock = api.request("/clock")
    if action == "enter":
        date = datetime.fromisoformat(record["decided_at"]).astimezone(NY).date()
        now = (now or datetime.now(NY)).astimezone(NY)
        next_close = datetime.fromisoformat(clock["next_close"]).astimezone(NY).date()
        if date != now.date() or next_close != date:
            raise PaperError("This proposal is not for today's Alpaca trading session.")
        if api.request("/positions/" + quote(symbol), allow_missing=True):
            raise PaperError("The paper account already holds this symbol.")
        no_open_orders(api, symbol)
        asset = api.request("/assets/" + quote(symbol))
        qty = Decimal(entry["qty"])
        if not asset.get("tradable") or (qty % 1 and not asset.get("fractionable")):
            raise PaperError("The asset does not support the approved order size.")
        if is_short(record) and not (account.get("shorting_enabled") and asset.get("shortable")
                                     and asset.get("easy_to_borrow")):
            raise ShortUnavailable("This stock can't be shorted in the paper account right now.")
        if qty * Decimal(entry["limit_price"]) > Decimal(account["buying_power"]):
            raise PaperError("The order exceeds the paper account's buying power.")
        order = entry
    else:
        if not clock.get("is_open"):
            raise PaperError("The regular market must be open for the paper exit.")
        filled = order_by_id(api, entry_id)
        if not filled or filled.get("status") not in {"filled", "canceled", "expired"}:
            raise PaperError("Wait for the entry order to finish or cancel its unfilled remainder first.")
        qty = Decimal(filled["filled_qty"])
        position = api.request("/positions/" + quote(symbol), allow_missing=True)
        if qty <= 0 or not position or position.get("side") != "long" or Decimal(position["qty"]) != qty:
            raise PaperError("The held quantity does not match Taylor's filled entry. Reconcile it in Alpaca.")
        no_open_orders(api, symbol)
        order = {"symbol": symbol, "qty": str(qty), "side": "sell", "type": "market",
                 "time_in_force": "day", "client_order_id": order_id}
    try:
        return api.request("/orders", order)
    except PaperError:
        existing = order_by_id(api, order_id)
        if existing:
            return existing
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["account", "preview", "enter", "exit", "status"])
    parser.add_argument("round_file", type=Path, nargs="?", help="Taylor's pending daily-round JSON")
    args = parser.parse_args()
    api = PaperAlpaca()
    try:
        if args.action == "account":
            account = api.request("/account")
            if account.get("status") != "ACTIVE" or account.get("trading_blocked") is not False:
                raise PaperError("The paper account is inactive or blocked from trading.")
            print("Alpaca Paper authenticated. Account is active and trading is unblocked.")
            return
        if args.round_file is None:
            parser.error("Supply the pending round JSON file.")
        record = json.loads(args.round_file.read_text(encoding="utf-8"))
        entry = plan(record)
        if args.action == "preview":
            result = entry
        elif args.action == "status":
            entry_id = entry["client_order_id"]
            result = {"entry": order_by_id(api, entry_id),
                      "exit": order_by_id(api, entry_id.removesuffix("-buy") + "-exit")}
        else:
            result = execute(api, record, args.action)
    except (PaperError, KeyError, ValueError, ArithmeticError, OSError) as error:
        parser.exit(1, f"Taylor paper: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
