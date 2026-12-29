"""Reconcile Taylor's approved trades on Alpaca Paper: buys, held setups and bear-market shorts."""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from urllib.parse import quote, urlencode

from examples.taylor_paper import (NY, PaperAlpaca, PaperError, ShortUnavailable, execute, is_short,
                                   no_open_orders, order_by_id, plan)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.towers import TowersSender  # noqa: E402

TERMINAL = {"filled", "canceled", "expired", "rejected"}
STOP_WORKING = {"new", "accepted", "pending_new", "partially_filled"}


def filled(order):
    return Decimal(str((order or {}).get("filled_qty") or 0))


def cancel(api, order, pause):
    if not order or order["status"] in TERMINAL:
        return order
    try:
        api.request("/orders/" + quote(order["id"], safe=""), method="DELETE")
    except PaperError:
        pass  # The request may have raced with a fill. Always reconcile.
    for _ in range(8):
        latest = order_by_id(api, order["client_order_id"])
        if latest and latest["status"] in TERMINAL:
            return latest
        pause(2)
    raise PaperError("Cancellation not confirmed; check the order in Alpaca Paper.")


def submit(api, payload):
    try:
        return api.request("/orders", payload)
    except PaperError:
        order = order_by_id(api, payload["client_order_id"])
        if order:
            return order
        raise


def settle_open_orders(api, symbol, pause=None, tries=6):
    """no_open_orders, waiting a little first: right after Taylor cancels a stop, Alpaca can still list it as open
    for a few seconds, and the exit then failed with "An open order already exists" (FDXF and MS, 2026-12-29)."""
    pause = pause or RETRY_PAUSE
    for attempt in range(tries):
        try:
            return no_open_orders(api, symbol)
        except PaperError:
            if attempt == tries - 1:
                raise
            pause(2)


RETRY_PAUSE = time.sleep


def sell(api, symbol, qty, order_id, **fields):
    position = api.request("/positions/" + quote(symbol), allow_missing=True)
    if not position or position.get("side") != "long" or Decimal(position["qty"]) != qty:
        raise PaperError("The position does not match Taylor's fills. Check Alpaca Paper.")
    settle_open_orders(api, symbol)
    return submit(api, {"symbol": symbol, "qty": str(qty), "side": "sell", "time_in_force": "day",
                        "client_order_id": order_id, **fields})


def reconcile(api, record, now, cutoff, pause=time.sleep, *, market_open=True):
    target = plan(record)
    symbol, buy = target["symbol"], target["client_order_id"]
    stop_id, exit_id = (buy.removesuffix("-buy") + suffix for suffix in ("-stop", "-exit"))
    entry = order_by_id(api, buy)
    if not entry:
        if now >= cutoff or not market_open:
            return {"status": "entry_window_closed"}
        entry = execute(api, record, "enter", now=now)
    if entry["status"] not in TERMINAL and not filled(entry) and now < cutoff:
        for _ in range(8):
            pause(2)
            entry = order_by_id(api, buy) or entry
            if filled(entry) or entry["status"] in TERMINAL:
                break
    if entry["status"] not in TERMINAL:
        if not market_open:
            raise PaperError("Market closed before the paper entry reached a terminal status.")
        entry = cancel(api, entry, pause)
    bought = filled(entry)
    if not bought:
        return {"status": "unfilled" if entry["status"] in TERMINAL else "entry_working"}

    stop, exit_order = order_by_id(api, stop_id), order_by_id(api, exit_id)
    remaining = bought - filled(stop) - filled(exit_order)
    if remaining < 0:
        raise PaperError("Paper sale fills exceed the entry. Check Alpaca Paper.")
    if remaining == 0:
        if api.request("/positions/" + quote(symbol), allow_missing=True):
            raise PaperError("Paper fills net to zero but the position is still open.")
        average = Decimal(entry["filled_avg_price"])
        proceeds = sum(filled(o) * Decimal(o["filled_avg_price"]) for o in (stop, exit_order) if filled(o))
        return {"status": "closed", "qty": str(bought), "entry_price": str(average),
                "exit_price": str(proceeds / bought), "pnl_usd": float(proceeds - average * bought)}
    if not market_open:
        raise PaperError("The market closed with shares still open. Check Alpaca Paper.")
    if exit_order:
        if exit_order["status"] in TERMINAL:
            raise PaperError("The paper exit finished with shares still open.")
        return {"status": "exit_working"}
    if now < cutoff and stop is None:
        pct = Decimal(str(record["trade"]["stop_loss_pct"]))
        if not 0 < pct < 100:
            raise PaperError("Invalid approved stop-loss percentage.")
        price = (Decimal(entry["filled_avg_price"]) * (1 - pct / 100)).quantize(
            Decimal("0.01"), rounding=ROUND_DOWN)
        try:
            stop = sell(api, symbol, remaining, stop_id, type="stop", stop_price=str(price))
        except PaperError:
            stop = order_by_id(api, stop_id)
            if not stop:
                sell(api, symbol, remaining, exit_id, type="market")
                return {"status": "emergency_exit"}
    if now < cutoff and stop and stop["status"] in STOP_WORKING:
        return {"status": "protected"}
    stop = cancel(api, stop, pause)
    remaining = bought - filled(stop)
    if remaining > 0:
        sell(api, symbol, remaining, exit_id, type="market")
        return {"status": "exit_working" if now >= cutoff else "emergency_exit"}
    return {"status": "exit_filled_awaiting_reconciliation"}


def cover(api, symbol, qty, order_id, **fields):
    """Buy back `qty` shorted shares."""
    position = api.request("/positions/" + quote(symbol), allow_missing=True)
    if not position or position.get("side") != "short" or abs(Decimal(position["qty"])) != qty:
        raise PaperError("The short position does not match Taylor's fills. Check Alpaca Paper.")
    settle_open_orders(api, symbol)
    return submit(api, {"symbol": symbol, "qty": str(qty), "side": "buy", "time_in_force": "day",
                        "client_order_id": order_id, **fields})


def reconcile_short(api, record, now, cutoff, pause=time.sleep, *, market_open=True):
    """A one-session short: sell at the open, a buy stop above the fill, buy back before the close.

    A short's loss has no ceiling, so the stop is good-till-canceled: it stays at the broker even if this job
    stops running (as it did 2026-12-17 to 21). A short left over from an earlier day is bought back at once."""
    target = plan(record)
    symbol, sale = target["symbol"], target["client_order_id"]
    stop_id, exit_id = (sale.removesuffix("-buy") + suffix for suffix in ("-stop", "-exit"))
    today = datetime.fromisoformat(record["decided_at"]).astimezone(NY).date() == now.date()
    due = now >= cutoff or not today
    entry = order_by_id(api, sale)
    if not entry:
        if due or not market_open:
            return {"status": "entry_window_closed"}
        try:
            entry = execute(api, record, "enter", now=now)
        except ShortUnavailable as error:
            return {"status": "unfilled", "reason": str(error)}
    if entry["status"] not in TERMINAL and not filled(entry) and not due:
        for _ in range(8):
            pause(2)
            entry = order_by_id(api, sale) or entry
            if filled(entry) or entry["status"] in TERMINAL:
                break
    if entry["status"] not in TERMINAL:
        if not market_open:
            raise PaperError("Market closed before the paper short reached a terminal status.")
        entry = cancel(api, entry, pause)
    sold = filled(entry)
    if not sold:
        return {"status": "unfilled"}

    stop, exit_order = order_by_id(api, stop_id), order_by_id(api, exit_id)
    remaining = sold - filled(stop) - filled(exit_order)
    if remaining < 0:
        raise PaperError("Paper buy-back fills exceed the short. Check Alpaca Paper.")
    if remaining == 0:
        if api.request("/positions/" + quote(symbol), allow_missing=True):
            raise PaperError("Paper fills net to zero but the position is still open.")
        average = Decimal(entry["filled_avg_price"])
        cost = sum(filled(o) * Decimal(o["filled_avg_price"]) for o in (stop, exit_order) if filled(o))
        return {"status": "closed", "side": "short", "qty": str(sold), "entry_price": str(average),
                "exit_price": str(cost / sold), "pnl_usd": float(average * sold - cost)}
    if not market_open:
        raise PaperError(f"The market closed with {symbol} still short. Its stop stays at the broker; it is bought back "
                         "at the next open.")
    if exit_order:
        if exit_order["status"] in TERMINAL:
            raise PaperError("The paper buy-back finished with shares still short.")
        return {"status": "exit_working"}
    if not due and stop is None:
        pct = Decimal(str(record["trade"]["stop_loss_pct"]))
        price = (Decimal(entry["filled_avg_price"]) * (1 + pct / 100)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        try:
            stop = cover(api, symbol, remaining, stop_id, type="stop", stop_price=str(price), time_in_force="gtc")
        except PaperError:
            stop = order_by_id(api, stop_id)
            if not stop:
                cover(api, symbol, remaining, exit_id, type="market")
                return {"status": "emergency_exit"}
    if not due and stop["status"] in STOP_WORKING:
        return {"status": "protected"}
    stop = cancel(api, stop, pause)
    remaining = sold - filled(stop)
    if remaining > 0:
        cover(api, symbol, remaining, exit_id, type="market")
        return {"status": "exit_working" if due else "emergency_exit"}
    return {"status": "exit_filled_awaiting_reconciliation"}


def hold_days(record):
    return int(record["trade"].get("hold_days", 1))


def sessions_held(api, record, now):
    """Trading sessions from the entry day through today, counting both (Alpaca's market calendar)."""
    start = datetime.fromisoformat(record["decided_at"]).astimezone(NY).date()
    days = api.request("/calendar?" + urlencode({"start": start.isoformat(), "end": now.date().isoformat()})) or []
    return sum(1 for d in days if d.get("date", "") <= now.date().isoformat())


def reconcile_held(api, record, now, cutoff, pause=time.sleep, *, market_open=True, exit_due=False):
    """A trade held for several sessions (record["trade"]["hold_days"] > 1, the tested setups).

    Entry as in reconcile(). Each session gets its own day stop (stem-stop-YYYYMMDD; day orders expire at the
    close, and fractional orders can't be good-till-canceled) at the approved stop below the entry fill. On the
    last session (exit_due) the stop is cancelled near the close and the rest is sold at market. Between
    sessions the position is simply held."""
    target = plan(record)
    symbol, buy = target["symbol"], target["client_order_id"]
    stem = buy.removesuffix("-buy")
    exit_id = stem + "-exit"
    entry = order_by_id(api, buy)
    if not entry:
        entered_today = datetime.fromisoformat(record["decided_at"]).astimezone(NY).date() == now.date()
        if now >= cutoff or not market_open or not entered_today:
            return {"status": "entry_window_closed"}
        entry = execute(api, record, "enter", now=now)
    if entry["status"] not in TERMINAL and not filled(entry) and now < cutoff:
        for _ in range(8):
            pause(2)
            entry = order_by_id(api, buy) or entry
            if filled(entry) or entry["status"] in TERMINAL:
                break
    if entry["status"] not in TERMINAL:
        if not market_open:
            raise PaperError("Market closed before the paper entry reached a terminal status.")
        entry = cancel(api, entry, pause)
    bought = filled(entry)
    if not bought:
        return {"status": "unfilled" if entry["status"] in TERMINAL else "entry_working"}

    after = datetime.fromisoformat(record["decided_at"]).astimezone(NY) - timedelta(days=1)
    sells = [o for o in api.request("/orders?" + urlencode({"status": "all", "symbols": symbol, "limit": 500,
                                                             "after": after.isoformat(), "direction": "asc"})) or []
             if o.get("client_order_id", "").startswith(stem + "-") and o.get("client_order_id") != buy]
    remaining = bought - sum((filled(o) for o in sells), Decimal(0))
    if remaining < 0:
        raise PaperError("Paper sale fills exceed the entry. Check Alpaca Paper.")
    if remaining == 0:
        if api.request("/positions/" + quote(symbol), allow_missing=True):
            raise PaperError("Paper fills net to zero but the position is still open.")
        average = Decimal(entry["filled_avg_price"])
        proceeds = sum(filled(o) * Decimal(o["filled_avg_price"]) for o in sells if filled(o))
        return {"status": "closed", "qty": str(bought), "entry_price": str(average),
                "exit_price": str(proceeds / bought), "pnl_usd": float(proceeds - average * bought),
                "hold_days": hold_days(record),
                "exit_at": max((o["filled_at"] for o in sells if filled(o) and o.get("filled_at")), default=None)}
    if not market_open:
        if exit_due:
            raise PaperError("The hold ended but shares are still open. Check Alpaca Paper.")
        return {"status": "held", "qty": str(remaining)}
    exit_order = next((o for o in sells if o["client_order_id"] == exit_id), None)
    if exit_order:
        if exit_order["status"] in TERMINAL:
            raise PaperError("The paper exit finished with shares still open.")
        return {"status": "exit_working"}
    stop_id = f"{stem}-stop-{now:%Y%m%d}"
    stop = next((o for o in sells if o["client_order_id"] == stop_id), None)
    if not (exit_due and now >= cutoff):
        if stop is None:
            for old in sells:  # an earlier session's stop should have expired; make sure before a new one
                if old["status"] not in TERMINAL:
                    cancel(api, old, pause)
                    return {"status": "old_stop_cancelled"}  # recount the fills on the next tick
            pct = Decimal(str(record["trade"]["stop_loss_pct"]))
            if not 0 < pct < 100:
                raise PaperError("Invalid approved stop-loss percentage.")
            price = (Decimal(entry["filled_avg_price"]) * (1 - pct / 100)).quantize(
                Decimal("0.01"), rounding=ROUND_DOWN)
            try:
                stop = sell(api, symbol, remaining, stop_id, type="stop", stop_price=str(price))
            except PaperError:
                stop = order_by_id(api, stop_id)
                if not stop:
                    sell(api, symbol, remaining, exit_id, type="market")
                    return {"status": "emergency_exit"}
        if stop["status"] in STOP_WORKING:
            return {"status": "protected", "exit_due": exit_due}
    stop = cancel(api, stop, pause)
    remaining -= filled(stop)
    if remaining > 0:
        sell(api, symbol, remaining, exit_id, type="market")
        return {"status": "exit_working" if exit_due and now >= cutoff else "emergency_exit"}
    return {"status": "exit_filled_awaiting_reconciliation"}


def holding_dir(root):
    return root / "paper" / "holding"


def load_holdings(root):
    """Multi-day trades and shorts still open: copies saved at entry, since the round itself is settled the next morning."""
    finished = {p.stem for p in (root / "paper").glob("*.json")}
    out = []
    for path in sorted(holding_dir(root).glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if rec["run_id"] in finished:
            path.unlink()
        else:
            out.append(rec)
    return out


CORE = "SPY"
CORE_PREFIX = "taylor-core-"


def core_enabled():
    """TAYLOR_SPY_CORE: keep the budget Taylor isn't using in SPY instead of cash."""
    return os.environ.get("TAYLOR_SPY_CORE", "").strip().lower() in {"1", "true", "yes"}


def trade_cost(record):
    return Decimal(str(record["trade"]["qty"])) * Decimal(str(record["trade"]["entry_usd"]))


def rebalance_core(api, root, now, budget, in_use, emit):
    """Hold (budget - money in today's open Taylor trades) in SPY: sell a slice when a trade needs the money,
    buy back after it exits. No stop and no sale before the close: the core is the long-term holding."""
    if any(o.get("client_order_id", "").startswith(CORE_PREFIX)
           for o in api.request("/orders?status=open&limit=500") or []):
        return {"status": "core_order_working"}
    position = api.request("/positions/" + CORE, allow_missing=True) or {}
    held = Decimal(str(position.get("qty") or 0))
    value = Decimal(str(position.get("market_value") or 0))
    target = max(Decimal(0), budget - in_use)
    diff = target - value
    if abs(diff) < max(Decimal(25), budget / 100):
        return {"status": "core_held", "value_usd": float(value), "target_usd": float(target)}
    stamp = now.strftime("%Y%m%d%H%M")
    if diff > 0:
        notional = diff.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        order = {"symbol": CORE, "notional": str(notional), "side": "buy", "type": "market",
                 "time_in_force": "day", "client_order_id": f"{CORE_PREFIX}{stamp}-buy"}
        text = f"SPY core: buying ${notional} so idle money stays invested (target ${target:.2f})."
    else:
        price = Decimal(str(position.get("current_price") or 0))
        if held <= 0 or price <= 0:
            return {"status": "core_held", "value_usd": float(value), "target_usd": float(target)}
        qty = min(held, (-diff / price).quantize(Decimal("0.0001"), rounding=ROUND_DOWN))
        if qty <= 0:
            return {"status": "core_held", "value_usd": float(value), "target_usd": float(target)}
        order = {"symbol": CORE, "qty": str(qty), "side": "sell", "type": "market",
                 "time_in_force": "day", "client_order_id": f"{CORE_PREFIX}{stamp}-sell"}
        text = f"SPY core: selling {qty} SPY (about ${-diff:.2f}) to fund today's trades (target ${target:.2f})."
    result = submit(api, order)
    log = root / "paper" / "core.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now.isoformat(), "order": order, "status": result.get("status")}) + "\n")
    emit({"agent": "Taylor", "type": "note", "kind": "spy-core", "symbol": CORE, "text": text})
    return {"status": "core_" + order["side"], "order": order}


def max_open(records):
    """How many positions Taylor may hold at once: his budget divided by his per-trade limit."""
    rules = records[0]["rules"] if records else {}
    budget = Decimal(str(rules.get("budget_usd", 200)))
    per_trade = Decimal(str(rules.get("max_position_usd", 100)))
    return max(1, int(budget // per_trade)) if per_trade > 0 else 1


def choose_records(api, records, now, *, allow_entry=True, batch=None, finished=frozenset(), holdings=()):
    """Today's Taylor orders to manage, plus new entries while their dollars fit his budget (positions still open).

    Several positions may be open at once (one per symbol). Any position or open order that is not one of
    today's Taylor trades blocks new entries, so Taylor never trades around something he does not manage."""
    start = datetime.combine(now.date(), datetime.min.time(), tzinfo=NY)
    orders = api.request("/orders?" + urlencode({"status": "all", "after": start.isoformat(), "limit": 500}))
    if len(orders) >= 500:
        raise PaperError("Too many paper orders to check the daily limit.")
    existing = {o["client_order_id"] for o in orders
                if o["client_order_id"].startswith("taylor-") and o["client_order_id"].endswith("-buy")
                and not o["client_order_id"].startswith(CORE_PREFIX)}  # SPY core buy-backs are not trades
    by_id = {plan(r)["client_order_id"]: r for r in records}
    # A hold entered today can already be settled out of pending/ (kept in paper/holding/) before the close.
    held_ids = {plan(r)["client_order_id"] for r in holdings}
    unknown = existing - set(by_id) - held_ids
    if unknown:
        raise PaperError("A Taylor order today does not match any pending round. Check Alpaca Paper.")
    managed = list(holdings) + [by_id[i] for i in sorted(existing) if i in by_id and i not in held_ids]
    if not allow_entry:
        return managed
    held = {r["trade"]["symbol"] for r in managed}
    stems = tuple(i.removesuffix("-buy") for i in existing) + tuple(
        plan(r)["client_order_id"].removesuffix("-buy") for r in holdings)
    positions = api.request("/positions") or []
    open_orders = api.request("/orders?status=open&limit=500") or []
    mine = stems + ((CORE_PREFIX,) if core_enabled() else ())
    allowed = held | ({CORE} if core_enabled() else set())
    if any(p.get("symbol") not in allowed for p in positions) or \
            any(not o.get("client_order_id", "").startswith(mine or ("\0",)) for o in open_orders):
        raise PaperError("An open position or order that Taylor does not manage exists. Check Alpaca Paper.")
    cost = lambda r: Decimal(str(r["trade"]["qty"])) * Decimal(str(r["trade"]["entry_usd"]))
    # The account's budget is the largest any of today's rounds carries: an all-day round saved with the old $200
    # default must not shrink the budget for the rest (JBL was never entered on 2026-12-16 because of that).
    budget = max(Decimal(str(r["rules"].get("budget_usd", 200))) for r in (records or holdings))
    in_use = sum((cost(r) for r in managed if r["run_id"] not in finished), Decimal(0))
    new = []
    shorts = sum(1 for i in existing if i in by_id and is_short(by_id[i]))
    for r in records:
        sym = r["trade"]["symbol"]
        if is_short(r) and r not in managed:
            if shorts >= int(r["rules"].get("max_shorts_per_day", 0)):
                continue
        if r in managed or r.get("manual_batch") != batch or sym in held or in_use + cost(r) > budget \
                or (sym == CORE and core_enabled()):
            continue
        new.append(r)
        shorts += is_short(r)
        held.add(sym)
        in_use += cost(r)
    return managed + new


def choose_record(api, records, now, *, allow_entry=True, batch=None):
    """The first record choose_records would act on (kept for older callers)."""
    chosen = choose_records(api, records, now, allow_entry=allow_entry, batch=batch)
    return chosen[0] if chosen else None


def settle_one(api, root, record, now, close, emit, market_open):
    run_id = record["run_id"]
    if Path(run_id).name != run_id or run_id in {"", ".", ".."}:
        raise PaperError("Invalid round identifier.")
    path = root / "paper" / f"{run_id}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    if is_short(record):
        # Kept before any order goes out: a short must stay managed even if a later step fails or its round is settled.
        held = holding_dir(root) / f"{run_id}.json"
        if not held.exists():
            held.parent.mkdir(parents=True, exist_ok=True)
            held.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        result = reconcile_short(api, record, now, close - timedelta(minutes=25), market_open=market_open)
        if result["status"] == "entry_window_closed":
            held.unlink(missing_ok=True)
    elif hold_days(record) > 1:
        due = sessions_held(api, record, now) >= hold_days(record)
        result = reconcile_held(api, record, now, close - timedelta(minutes=25), market_open=market_open,
                                exit_due=due)
        held = holding_dir(root) / f"{run_id}.json"
        if result["status"] not in {"closed", "unfilled", "entry_window_closed", "entry_working"} and not held.exists():
            held.parent.mkdir(parents=True, exist_ok=True)
            held.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    else:
        result = reconcile(api, record, now, close - timedelta(minutes=25), market_open=market_open)
    event = {"agent": "Taylor", "id": f"{run_id}-alpaca-paper", "symbol": record["trade"]["symbol"]}
    if result["status"] in {"closed", "unfilled"}:
        if result["status"] == "closed":
            event.update(status="closed", pnl=result["pnl_usd"], qty=float(result["qty"]),
                         feedback="Alpaca Paper recorded the entry and exit fills.")
        else:
            event.update(status="canceled", reason=result.get("reason", "Alpaca Paper entry ended without a fill."))
        emit(event)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        (holding_dir(root) / f"{run_id}.json").unlink(missing_ok=True)
    elif result["status"] == "protected" and hold_days(record) > 1:
        emit({**event, "status": "open", "side": "buy",
              "reason": f"Alpaca Paper position held with today's stop (hold up to {hold_days(record)} sessions)."})
    elif result["status"] == "protected" and is_short(record):
        emit({**event, "status": "open", "side": "short",
              "reason": "Alpaca Paper short filled and its buy-back stop confirmed. It is bought back before the close."})
    elif result["status"] == "protected":
        emit({**event, "status": "open", "side": "buy", "reason": "Alpaca Paper entry filled and stop confirmed."})
    elif result["status"] == "emergency_exit":
        emit({**event, "id": f"{run_id}-stop-alert", "type": "note", "kind": "paper-alert",
              "text": "Alpaca Paper stop unavailable. Emergency exit submitted; confirm position is flat."})
    return result


def tick(api, root, emit, execute_orders, now=None, *, allow_entry=True, batch=None):
    now = (now or datetime.now(NY)).astimezone(NY)
    core = core_enabled() and allow_entry
    records = []
    for path in sorted((root / "pending").glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        if not rec.get("trade") or datetime.fromisoformat(rec["decided_at"]).astimezone(NY).date() != now.date():
            continue
        try:
            plan(rec)
        except PaperError:
            continue
        records.append(rec)
    holdings = [h for h in load_holdings(root) if h["run_id"] not in {r["run_id"] for r in records}]
    if not records and not holdings and not (core and execute_orders):
        return {"status": "no_approved_long"}
    if not execute_orders:
        return {"status": "preview", "orders": [plan(r) for r in records],
                "holding": [h["trade"]["symbol"] for h in holdings]}
    clock = api.request("/clock")
    close = datetime.fromisoformat(clock["next_close"]).astimezone(NY)
    market_open = clock.get("is_open") and close.date() == now.date()
    if not market_open:
        next_open = datetime.fromisoformat(clock["next_open"]).astimezone(NY)
        if next_open.date() == now.date():
            return {"status": "awaiting_open"}
        if not records and not holdings:
            return {"status": "market_closed"}
    report, chosen = {"status": "no_approved_long"}, []
    if records or holdings:
        finished = {p.stem for p in (root / "paper").glob("*.json")}
        chosen = choose_records(api, records, now, allow_entry=allow_entry, batch=batch, finished=finished,
                                holdings=holdings)
        report = {"status": "no_new_entry"}
        results, errors = {}, []
        for record in chosen:  # one broken symbol must not stop Taylor from protecting the others
            try:
                results[record["run_id"]] = settle_one(api, root, record, now, close, emit, market_open)
            except (PaperError, KeyError, ValueError, ArithmeticError) as error:
                errors.append(f"{record['trade']['symbol']}: {error}")
        if errors:
            raise PaperError("; ".join(errors))
        if len(results) == 1:
            report = next(iter(results.values()))
        elif results:
            report = {"status": "several", "positions": results}
    if core and market_open:
        rules_from = (records or holdings or [{"rules": {}}])[0]["rules"]
        budget = Decimal(os.environ.get("TAYLOR_BUDGET_USD", "").strip() or str(rules_from.get("budget_usd", 200)))
        finished = {p.stem for p in (root / "paper").glob("*.json")}
        in_use = sum((trade_cost(r) for r in chosen if r["run_id"] not in finished), Decimal(0))
        report = {**report, "core": rebalance_core(api, root, now, budget, in_use, emit)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--execute", action="store_true", help="Enable Alpaca Paper order submissions")
    parser.add_argument("--reconcile-only", action="store_true", help="Manage existing Taylor orders and block new entries")
    parser.add_argument("--batch", help="Open a position only from this on-demand test")
    args = parser.parse_args()
    sender = TowersSender()
    def emit(event):
        previous_errors = len(sender.errors)
        if sender.urls:
            sender(event)
        if len(sender.errors) != previous_errors:
            raise PaperError("The dashboard did not accept Taylor's update.")
    try:
        report = tick(PaperAlpaca(), args.state, emit, args.execute,
                      allow_entry=not args.reconcile_only, batch=args.batch)
        print(json.dumps(report))
    except (PaperError, KeyError, ValueError, ArithmeticError, OSError) as error:
        if sender.urls:
            sender({"agent": "Taylor", "type": "note", "kind": "paper-alert",
                    "text": f"Alpaca Paper needs attention: {error}"})
        parser.exit(1, f"Taylor Paper: {error}\n")


if __name__ == "__main__":
    main()
