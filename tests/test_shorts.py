"""Bear-market shorts: which stocks, what size, and that a paper short is always stopped and bought back."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from examples import taylor_auto
from examples.taylor_paper import PaperError, plan
from predictors import regimes
from predictors.council import RiskRules, Taylor, run_council_round, settle_council_round
from predictors.ledger import Ledger
from predictors.providers import get_provider
from predictors.setups import BREAKDOWN, detect, detect_short

NOW = datetime.fromisoformat("2026-12-22T10:00:00-05:00")
CUTOFF = datetime.fromisoformat("2026-12-22T15:35:00-05:00")
NEXT = datetime.fromisoformat("2026-12-23T09:40:00-05:00")


def low_bars(last=80.0, volume=3e6):
    bars = [(f"d{i}", 100, 101, 99, 100.0, 1e6) for i in range(259)]
    return bars + [("d259", 84, 85, last - 1, last, volume)]


def short_round(run_id="XYZ-short", symbol="XYZ", **trade):
    return {"status": "pending", "passed": True, "run_id": run_id, "decided_at": "2026-12-22T12:07:00+00:00",
            "regime": "bear", "votes": {n: {"vote": "no"} for n in ("Patrick", "Matthew", "Clayton")},
            "risk_checks": [["size", True]],
            "rules": {"max_position_usd": 500, "budget_usd": 1500, "setup_rules": True, "shorts": True,
                      "short_max_usd": 150, "max_shorts_per_day": 2, "stop_loss_pct": 5, "starter_usd": 50},
            "trade": {"symbol": symbol, "qty": 1, "side": "SELL", "entry_usd": 100, "stop_loss_pct": 5, "hold_days": 1,
                      "setup": BREAKDOWN, "approved_by": "short_rule", "limit_slack_pct": 3, **trade}}


class Broker:
    """A tiny Alpaca Paper: market and marketable limit orders fill at once at self.price, stops wait."""

    def __init__(self, price=100.0, shortable=True, reject_stops=False):
        self.price, self.shortable, self.reject_stops = price, shortable, reject_stops
        self.orders, self.qty, self.now = {}, 0, NOW

    def fill(self, o):
        o.update(status="filled", filled_qty=o["qty"], filled_avg_price=str(self.price), filled_at="x")
        self.qty += int(o["qty"]) * (1 if o["side"] == "buy" else -1)

    def move(self, price):
        self.price = price
        for o in self.orders.values():
            if o["status"] == "accepted" and price >= float(o["stop_price"]):
                self.fill(o)

    def request(self, path, payload=None, *, allow_missing=False, method=None):
        if payload:
            if payload["type"] == "stop" and self.reject_stops:
                raise PaperError("stop rejected")
            o = {**payload, "id": payload["client_order_id"], "status": "accepted", "filled_qty": "0"}
            self.orders[o["id"]] = o
            if o["type"] != "stop":
                self.fill(o)
            return o
        if method == "DELETE":
            self.orders[path.split("/")[-1]]["status"] = "canceled"
            return None
        if path.startswith("/orders:by_client_order_id?"):
            return self.orders.get(path.split("=")[-1])
        if path.startswith("/orders?"):
            return [o for o in self.orders.values() if "status=all" in path or o["status"] == "accepted"]
        if path == "/positions":
            return [{"symbol": "XYZ", "qty": str(self.qty)}] if self.qty else []
        if path.startswith("/positions/"):
            return {"qty": str(self.qty), "side": "short" if self.qty < 0 else "long"} if self.qty else None
        if path.startswith("/assets/"):
            return {"tradable": True, "fractionable": True, "shortable": self.shortable, "easy_to_borrow": self.shortable}
        if path == "/account":
            return {"status": "ACTIVE", "trading_blocked": False, "buying_power": "5000", "shorting_enabled": True}
        if path == "/clock":
            day = self.now.date().isoformat()
            return {"is_open": True, "next_close": f"{day}T16:00:00-05:00", "next_open": f"{day}T09:30:00-05:00"}
        raise AssertionError(path)


class PickTests(unittest.TestCase):
    def test_new_low_on_volume_is_a_short_not_a_buy(self):
        setup = detect_short(low_bars())
        self.assertEqual((setup["name"], setup["side"], setup["hold_days"]), (BREAKDOWN, "SELL", 1))
        self.assertIsNone(detect(low_bars()))

    def test_no_short_without_volume_a_low_or_a_fitting_price(self):
        self.assertIsNone(detect_short(low_bars(volume=1.1e6)))
        self.assertIsNone(detect_short(low_bars(last=100.0)))
        self.assertIsNone(detect_short(low_bars(), max_price=70))

    def test_only_in_a_bear_market(self):
        self.assertEqual([r for r in regimes.LABELS if regimes.setup_allowed(BREAKDOWN, r)], ["bear"])


class SizeTests(unittest.TestCase):
    CASE = {"ticker": "XYZ", "research": [], "prior_closes_usd": [90, 85, 60.0], "horizon": "next session close"}

    def test_whole_shares_under_the_short_limit(self):
        t = Taylor(RiskRules(budget_usd=1500, max_position_usd=500, shorts=True))
        p = t.propose({**self.CASE, "setup": detect_short(low_bars())}, {"direction": "up"})
        self.assertEqual((p["side"], p["qty"], p["stop_loss_pct"], p["hold_days"]), ("SELL", 2, 5.0, 1))
        self.assertTrue(all(ok for _, ok in t.risk_checks({**p, "approved_by": "short_rule"})))
        t.shorts_today = 2
        self.assertFalse(all(ok for _, ok in t.risk_checks(p)))

    def test_risk_sizing_never_lifts_a_short_over_its_limit(self):
        t = Taylor(RiskRules(budget_usd=1500, max_position_usd=500, shorts=True, risk_sizing=True))
        p = t.propose({**self.CASE, "setup": detect_short(low_bars())}, {"direction": "up"})
        self.assertLessEqual(t.size_by_risk(p, self.CASE, [0.9, 0.9], 3)["qty"] * 60, 150)

    def test_off_by_default(self):
        p = Taylor().propose({**self.CASE, "setup": detect_short(low_bars())}, {"direction": "up"})
        self.assertEqual((p["side"], p.get("setup")), ("BUY", None))
        with patch.dict("os.environ", {"TAYLOR_SHORTS": "true"}):
            self.assertTrue(RiskRules.from_env().shorts)


class CouncilTests(unittest.TestCase):
    def test_a_voted_down_bear_short_still_goes_to_paper_and_is_scored_as_a_short(self):
        case = {"case_id": "XYZ-1", "ticker": "XYZ", "as_of": "2026-12-21", "horizon": "next session close",
                "benchmark": "S&P 500", "benchmark_expected_return_pct": 0.05, "prior_closes_usd": [90, 85, 80.0],
                "research": [], "setup": detect_short(low_bars())}
        with tempfile.TemporaryDirectory() as tmp:
            ledger, provider = Ledger(f"{tmp}/l.jsonl"), get_provider("mock")
            rec = run_council_round(case, provider, ledger, defer_outcome=True,
                                    taylor=Taylor(RiskRules(budget_usd=1500, max_position_usd=500, shorts=True)))
            self.assertEqual((rec["trade"]["side"], rec["trade"]["qty"], rec["trade"]["hold_days"]), ("SELL", 1, 1))
            rec.update(regime="bear", decided_at="2026-12-22T12:07:00+00:00")
            with patch.dict("os.environ", {"TAYLOR_MAX_POSITION_USD": "500"}):
                self.assertEqual(plan(rec)["side"], "sell")
            done = settle_council_round(rec, {"date": "2026-12-22", "open_usd": 80, "close_usd": 78}, provider, ledger)
            self.assertEqual(done["outcome"]["taylor_pnl_usd"], 2.0)


@patch.dict("os.environ", {"TAYLOR_MAX_POSITION_USD": "500", "TAYLOR_SPY_CORE": ""})
class PaperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "pending").mkdir()
        self.addCleanup(self.tmp.cleanup)

    def save(self, *records):
        for r in records:
            (self.root / "pending" / f"{r['run_id']}.json").write_text(json.dumps(r))

    def tick(self, api, now):
        api.now = now
        events = []
        with patch("examples.taylor_auto.time.sleep"):
            return taylor_auto.tick(api, self.root, events.append, True, now=now), events

    def order(self, api, kind):
        return next(o for i, o in api.orders.items() if i.endswith(kind))

    def test_plan_refuses_unsafe_shorts(self):
        self.assertEqual((plan(short_round())["side"], plan(short_round())["limit_price"]), ("sell", "97.00"))
        for bad in ({"qty": 0.5}, {"qty": 2}, {"stop_loss_pct": 0}, {"stop_loss_pct": 9}, {"hold_days": 10}):
            with self.assertRaises(PaperError, msg=bad):
                plan(short_round(**bad))
        for change in ({"regime": "crash"}, {"regime": None}, {"rules": {**short_round()["rules"], "shorts": False}},
                       {"ruling": {"ruling": "no_go"}}):
            with self.assertRaises(PaperError, msg=change):
                plan({**short_round(), **change})

    def test_short_is_stopped_then_bought_back_before_the_close(self):
        api = Broker()
        self.save(short_round())
        self.assertEqual(self.tick(api, NOW)[0]["status"], "protected")
        stop = self.order(api, "-stop")
        self.assertEqual((api.qty, stop["side"], stop["stop_price"], stop["time_in_force"]), (-1, "buy", "105.00", "gtc"))
        api.move(96)
        self.assertEqual(self.tick(api, CUTOFF)[0]["status"], "exit_working")
        report, events = self.tick(api, CUTOFF)
        self.assertEqual((report["status"], report["pnl_usd"], api.qty), ("closed", 4.0, 0))
        self.assertEqual(events[0]["pnl"], 4.0)
        self.assertFalse(list((self.root / "paper" / "holding").glob("*.json")))

    def test_stop_buys_back_when_the_price_jumps(self):
        api = Broker()
        self.save(short_round())
        self.tick(api, NOW)
        api.move(106)
        report, _ = self.tick(api, NOW)
        self.assertEqual((report["status"], report["pnl_usd"], api.qty), ("closed", -6.0, 0))

    def test_a_short_left_over_from_yesterday_is_bought_back_at_once(self):
        api = Broker()
        rec = short_round()
        self.save(rec)
        self.tick(api, NOW)
        (self.root / "pending" / f"{rec['run_id']}.json").unlink()  # settled the next morning
        self.assertEqual(self.tick(api, NEXT)[0]["status"], "exit_working")
        self.assertEqual((self.tick(api, NEXT)[0]["status"], api.qty), ("closed", 0))

    def test_bought_back_at_once_if_the_stop_is_refused(self):
        api = Broker(reject_stops=True)
        self.save(short_round())
        self.assertEqual((self.tick(api, NOW)[0]["status"], api.qty), ("emergency_exit", 0))

    def test_unborrowable_stock_is_skipped_without_an_alarm(self):
        api = Broker(shortable=False)
        self.save(short_round())
        self.assertEqual((self.tick(api, NOW)[0]["status"], api.orders), ("unfilled", {}))

    def test_daily_short_limit(self):
        recs = [short_round(f"r{i}", s) for i, s in enumerate(("AAA", "BBB", "CCC"))]
        chosen = taylor_auto.choose_records(Broker(), recs, NOW)
        self.assertEqual([r["trade"]["symbol"] for r in chosen], ["AAA", "BBB"])


if __name__ == "__main__":
    unittest.main()
