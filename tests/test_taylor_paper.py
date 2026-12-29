import unittest
from datetime import datetime
from unittest.mock import Mock, patch

from examples.taylor_paper import PaperError, execute, plan
from examples.taylor_auto import choose_record, choose_records, max_open, reconcile, reconcile_held


def approved_round():
    return {
        "status": "pending", "passed": True, "run_id": "XYZ-test",
        "decided_at": "2026-12-07T12:07:00+00:00",
        "votes": {"Patrick": {"vote": "yes"}, "Clayton": {"vote": "yes"}},
        "risk_checks": [["size", True]],
        "rules": {"max_position_usd": 100},
        "trade": {"symbol": "XYZ", "qty": 0.5, "side": "BUY", "entry_usd": 195, "stop_loss_pct": 5},
    }


class TaylorPaperTests(unittest.TestCase):
    def test_limit_plan_refuses_shorts_and_failed_checks(self):
        record = approved_round()
        self.assertEqual(plan(record)["limit_price"], "195.00")
        record["trade"]["side"] = "SELL"
        with self.assertRaises(PaperError):
            plan(record)
        record["trade"]["side"] = "BUY"
        record["risk_checks"] = [["size", False]]
        with self.assertRaises(PaperError):
            plan(record)

    def test_position_ceiling_comes_from_the_workflow(self):
        record = approved_round()
        record["rules"]["max_position_usd"] = 2000
        record["trade"]["qty"] = 10  # $1,950
        with patch.dict("os.environ", {}, clear=False) as env:
            env.pop("TAYLOR_MAX_POSITION_USD", None)
            with self.assertRaisesRegex(PaperError, "cap"):
                plan(record)  # default ceiling stays $100
            env["TAYLOR_MAX_POSITION_USD"] = "2000"
            self.assertEqual(plan(record)["qty"], "10")
            env["TAYLOR_MAX_POSITION_USD"] = "5000"
            record["trade"]["qty"] = 20  # $3,900: over the round's own $2,000 rule
            with self.assertRaisesRegex(PaperError, "cap"):
                plan(record)

    def test_same_order_is_never_resubmitted(self):
        api = Mock()
        api.request.return_value = {"status": "accepted"}
        self.assertEqual(execute(api, approved_round(), "enter")["status"], "accepted")
        self.assertEqual(api.request.call_count, 1)

    def test_submits_same_day_capped_order(self):
        api = Mock()
        api.request.side_effect = [None, {"status": "ACTIVE", "trading_blocked": False, "buying_power": "100"},
                                   {"next_close": "2026-12-07T16:00:00-05:00"}, None, [],
                                   {"tradable": True, "fractionable": True}, {"status": "accepted"}]
        now = datetime.fromisoformat("2026-12-07T09:50:00-05:00")
        self.assertEqual(execute(api, approved_round(), "enter", now=now)["status"], "accepted")
        self.assertEqual(api.request.call_args.args, ("/orders", plan(approved_round())))

    def test_exit_blocks_unrelated_holdings(self):
        api = Mock()
        api.request.side_effect = [None, {"status": "ACTIVE", "trading_blocked": False}, {"is_open": True},
                                   {"status": "filled", "filled_qty": "0.5"}, {"side": "long", "qty": "1"}]
        with self.assertRaisesRegex(PaperError, "does not match"):
            execute(api, approved_round(), "exit")

    def test_auto_protects_final_partial_fill(self):
        api = Mock()
        now = datetime.fromisoformat("2026-12-07T10:00:00-05:00")
        cutoff = datetime.fromisoformat("2026-12-07T15:35:00-05:00")
        partial = {"status": "partially_filled", "filled_qty": "0.2"}
        entry = {"status": "canceled", "filled_qty": "0.3", "filled_avg_price": "190.00"}
        with patch("examples.taylor_auto.order_by_id", side_effect=[partial, None, None]), \
                patch("examples.taylor_auto.cancel", return_value=entry) as cancel, \
                patch("examples.taylor_auto.sell", return_value={"status": "accepted"}) as sell:
            report = reconcile(api, approved_round(), now, cutoff)
        self.assertEqual(report["status"], "protected")
        cancel.assert_called_once()
        self.assertEqual(str(sell.call_args.args[2]), "0.3")
        self.assertEqual(sell.call_args.kwargs, {"type": "stop", "stop_price": "180.50"})

    def test_close_reconciles_stop_fill_during_cancellation(self):
        api = Mock()
        cutoff = datetime.fromisoformat("2026-12-07T15:35:00-05:00")
        entry = {"status": "filled", "filled_qty": "0.5", "filled_avg_price": "190.00"}
        stop = {"status": "accepted", "filled_qty": "0"}
        final_stop = {"status": "canceled", "filled_qty": "0.1"}
        with patch("examples.taylor_auto.order_by_id", side_effect=[entry, stop, None]), \
                patch("examples.taylor_auto.cancel", return_value=final_stop), \
                patch("examples.taylor_auto.sell") as sell:
            report = reconcile(api, approved_round(), cutoff, cutoff)
        self.assertEqual(report["status"], "exit_working")
        self.assertEqual(str(sell.call_args.args[2]), "0.4")
        self.assertEqual(sell.call_args.kwargs, {"type": "market"})

    def test_exit_combines_broker_fills(self):
        api = Mock()
        api.request.return_value = None
        cutoff = datetime.fromisoformat("2026-12-07T15:35:00-05:00")
        buy = {"status": "filled", "filled_qty": "0.5", "filled_avg_price": "190.00"}
        stop = {"status": "canceled", "filled_qty": "0.1", "filled_avg_price": "180.00"}
        exit_order = {"status": "filled", "filled_qty": "0.4", "filled_avg_price": "187.50"}
        with patch("examples.taylor_auto.order_by_id", side_effect=[buy, stop, exit_order]):
            report = reconcile(api, approved_round(), cutoff, cutoff)
        self.assertEqual(report["status"], "closed")
        self.assertEqual(report["pnl_usd"], -2)

    def test_rejected_stop_triggers_emergency_exit(self):
        api = Mock()
        now = datetime.fromisoformat("2026-12-07T10:00:00-05:00")
        cutoff = datetime.fromisoformat("2026-12-07T15:35:00-05:00")
        buy = {"status": "filled", "filled_qty": "0.5", "filled_avg_price": "190.00"}
        with patch("examples.taylor_auto.order_by_id", side_effect=[buy, None, None, None]), \
                patch("examples.taylor_auto.sell", side_effect=[PaperError("stop rejected"), {}]) as sell:
            report = reconcile(api, approved_round(), now, cutoff)
        self.assertEqual(report["status"], "emergency_exit")
        self.assertEqual([call.kwargs["type"] for call in sell.call_args_list], ["stop", "market"])

    def test_paused_schedule_can_only_reconcile_existing_order(self):
        api = Mock()
        now = datetime.fromisoformat("2026-12-07T11:00:00-05:00")
        rec = approved_round()
        api.request.return_value = []
        self.assertIsNone(choose_record(api, [rec], now, allow_entry=False))
        api.request.return_value = [{"client_order_id": plan(rec)["client_order_id"]}]
        self.assertIs(choose_record(api, [rec], now, allow_entry=False), rec)

    def test_manual_batch_does_not_open_a_scheduled_candidate(self):
        api = Mock()
        api.request.return_value = []
        now = datetime.fromisoformat("2026-12-07T11:00:00-05:00")
        scheduled = approved_round()
        manual = {**scheduled, "run_id": "manual", "manual_batch": "1234"}
        self.assertIs(choose_record(api, [scheduled, manual], now), scheduled)
        self.assertIs(choose_record(api, [scheduled, manual], now, batch="1234"), manual)


class TaylorSeveralPositionsTests(unittest.TestCase):
    def rounds(self, *symbols):
        out = []
        for s in symbols:
            r = approved_round()
            r["run_id"], r["trade"] = f"{s}-test", {**r["trade"], "symbol": s}
            r["rules"] = {"budget_usd": 200, "max_position_usd": 100}
            out.append(r)
        return out

    def api(self, orders=(), positions=(), open_orders=()):
        api = Mock()
        def request(path, *a, **k):
            if path.startswith("/positions"):
                return list(positions)
            if path.startswith("/orders?status=open"):
                return list(open_orders)
            return list(orders)
        api.request.side_effect = request
        return api

    def test_opens_up_to_budget_over_per_trade_limit(self):
        now = datetime.fromisoformat("2026-12-08T10:00:00-05:00")
        recs = self.rounds("AAA", "BBB", "CCC")
        self.assertEqual(max_open(recs), 2)
        chosen = choose_records(self.api(), recs, now)
        self.assertEqual([r["trade"]["symbol"] for r in chosen], ["AAA", "BBB"])

    def test_small_default_budget_on_first_round_does_not_shrink_the_account(self):
        now = datetime.fromisoformat("2026-12-08T10:00:00-05:00")
        recs = self.rounds("AAA", "BBB", "CCC")
        for r in recs[1:]:
            r["rules"] = {"budget_usd": 1500, "max_position_usd": 500}
        chosen = choose_records(self.api(), recs, now)
        self.assertEqual([r["trade"]["symbol"] for r in chosen], ["AAA", "BBB", "CCC"])

    def test_manages_open_one_and_adds_another(self):
        now = datetime.fromisoformat("2026-12-08T11:00:00-05:00")
        a, b = self.rounds("AAA", "BBB")
        buy = plan(a)["client_order_id"]
        stop = buy.removesuffix("-buy") + "-stop"
        api = self.api(orders=[{"client_order_id": buy}], positions=[{"symbol": "AAA"}],
                       open_orders=[{"client_order_id": stop}])
        self.assertEqual([r["run_id"] for r in choose_records(api, [a, b], now)], ["AAA-test", "BBB-test"])
        # no room once two are open; a finished one frees its slot
        c, = self.rounds("CCC")
        both = [{"client_order_id": buy}, {"client_order_id": plan(b)["client_order_id"]}]
        api = self.api(orders=both, positions=[{"symbol": "AAA"}, {"symbol": "BBB"}])
        self.assertNotIn(c, choose_records(api, [a, b, c], now))
        self.assertIn(c, choose_records(api, [a, b, c], now, finished={"AAA-test"}))

    def test_foreign_position_blocks_new_entries(self):
        now = datetime.fromisoformat("2026-12-08T11:00:00-05:00")
        with self.assertRaisesRegex(PaperError, "does not manage"):
            choose_records(self.api(positions=[{"symbol": "ZZZ"}]), self.rounds("AAA"), now)
        with self.assertRaisesRegex(PaperError, "does not manage"):
            choose_records(self.api(open_orders=[{"client_order_id": "someone-else"}]), self.rounds("AAA"), now)


class SpyCoreTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.now = datetime.fromisoformat("2026-12-08T11:00:00-05:00")

    def tearDown(self):
        self.tmp.cleanup()

    def api(self, position=None, open_orders=()):
        api = Mock()
        sent = []
        def request(path, payload=None, **k):
            if payload is not None:
                sent.append(payload)
                return {"status": "accepted"}
            if path.startswith("/orders?status=open"):
                return list(open_orders)
            if path == "/positions/SPY":
                return position
            if path.startswith("/orders:by_client_order_id"):
                return None
            return []
        api.request.side_effect = request
        return api, sent

    def test_buys_idle_budget_then_sells_a_slice_for_a_trade(self):
        from decimal import Decimal
        from examples.taylor_auto import rebalance_core
        api, sent = self.api(position=None)
        r = rebalance_core(api, self.root, self.now, Decimal(1500), Decimal(0), lambda e: None)
        self.assertEqual(r["status"], "core_buy")
        self.assertEqual(sent[0]["notional"], "1500.00")
        api, sent = self.api(position={"qty": "2", "market_value": "1500", "current_price": "750"})
        r = rebalance_core(api, self.root, self.now, Decimal(1500), Decimal(300), lambda e: None)
        self.assertEqual((r["status"], sent[0]["side"], Decimal(sent[0]["qty"])), ("core_sell", "sell", Decimal("0.4")))
        self.assertTrue((self.root / "paper" / "core.jsonl").exists())

    def test_small_drift_and_working_order_leave_it_alone(self):
        from decimal import Decimal
        from examples.taylor_auto import rebalance_core
        api, sent = self.api(position={"qty": "2", "market_value": "1490", "current_price": "745"})
        self.assertEqual(rebalance_core(api, self.root, self.now, Decimal(1500), Decimal(0), print)["status"], "core_held")
        api, sent = self.api(open_orders=[{"client_order_id": "taylor-core-x-buy"}])
        self.assertEqual(rebalance_core(api, self.root, self.now, Decimal(1500), Decimal(0), print)["status"],
                         "core_order_working")
        self.assertEqual(sent, [])

    def test_core_position_does_not_block_entries_when_on(self):
        rec = approved_round()
        rec["rules"] = {"budget_usd": 1500, "max_position_usd": 500}
        api = Mock()
        api.request.side_effect = lambda path, *a, **k: [{"symbol": "SPY"}] if path == "/positions" else []
        with patch.dict("os.environ", {"TAYLOR_SPY_CORE": "true"}):
            self.assertEqual(choose_records(api, [rec], self.now), [rec])
        with patch.dict("os.environ", {"TAYLOR_SPY_CORE": ""}), self.assertRaises(PaperError):
            choose_records(api, [rec], self.now)

    def test_core_buy_back_today_is_not_an_unknown_trade(self):
        # 2026-12-10: a SPY core buy-back (taylor-core-...-buy) made every later tick fail with
        # "A Taylor order today does not match any pending round".
        rec = approved_round()
        rec["rules"] = {"budget_usd": 1500, "max_position_usd": 500}
        core_buy = {"client_order_id": "taylor-core-202612101308-buy", "symbol": "SPY"}
        api = Mock()
        api.request.side_effect = lambda path, *a, **k: (
            [{"symbol": "SPY"}] if path == "/positions" else [] if path.startswith("/orders?status=open") else [core_buy])
        with patch.dict("os.environ", {"TAYLOR_SPY_CORE": "true"}):
            self.assertEqual(choose_records(api, [rec], self.now), [rec])

    def test_hold_entered_today_and_settled_out_of_pending_is_known(self):
        # 2026-12-15: YUM's round moved to paper/holding/ the same evening; its buy made later ticks fail.
        rec = approved_round()
        rec["rules"] = {"budget_usd": 1500, "max_position_usd": 500}
        buy = {"client_order_id": plan(rec)["client_order_id"], "symbol": rec["trade"]["symbol"]}
        api = Mock()
        api.request.side_effect = lambda path, *a, **k: (
            [] if path == "/positions" or path.startswith("/orders?status=open") else [buy])
        with patch.dict("os.environ", {"TAYLOR_SPY_CORE": "true"}):
            self.assertEqual(choose_records(api, [], self.now, holdings=[rec]), [rec])


class UnfreezeApprovalTests(unittest.TestCase):
    """council.py's new approvals (Nate 2026-12-08) are re-checked from the record before any paper order."""

    def rec(self, **trade):
        r = approved_round()
        r["votes"] = {"Patrick": {"vote": "no"}, "Matthew": {"vote": "no"}, "Clayton": {"vote": "no"}}
        r["rules"] = {"max_position_usd": 100, "setup_rules": True, "starter_usd": 50}
        r["trade"].update(trade)
        return r

    def test_gap_and_go_rule_needs_the_setup(self):
        self.assertTrue(plan(self.rec(approved_by="gap_and_go_rule", setup="gap_and_go", hold_days=10)))
        with self.assertRaisesRegex(PaperError, "approval"):
            plan(self.rec(approved_by="gap_and_go_rule", setup="breakout"))
        r = self.rec(approved_by="gap_and_go_rule", setup="gap_and_go")
        r["rules"]["setup_rules"] = False
        with self.assertRaisesRegex(PaperError, "approval"):
            plan(r)

    def test_breakout_needs_patricks_yes(self):
        r = self.rec(approved_by="patrick_breakout", setup="breakout")
        with self.assertRaisesRegex(PaperError, "approval"):
            plan(r)
        r["votes"]["Patrick"]["vote"] = "yes"
        self.assertTrue(plan(r))

    def test_starter_must_be_small(self):
        self.assertTrue(plan(self.rec(approved_by="starter", qty=0.25)))  # $48.75
        with self.assertRaisesRegex(PaperError, "approval"):
            plan(self.rec(approved_by="starter", qty=0.5))  # $97.50

    def test_bad_hold_and_unknown_approval(self):
        with self.assertRaisesRegex(PaperError, "Hold days"):
            plan(self.rec(approved_by="gap_and_go_rule", setup="gap_and_go", hold_days=30))
        with self.assertRaisesRegex(PaperError, "approval"):
            plan(self.rec(approved_by="hunch"))
        with self.assertRaisesRegex(PaperError, "two yes"):
            plan(self.rec())


class HeldTradeTests(unittest.TestCase):
    """Gap-and-go and breakout trades are held up to 10 sessions with a fresh day stop each session."""

    def rec(self):
        r = approved_round()
        r["rules"] = {"max_position_usd": 100, "budget_usd": 200, "setup_rules": True}
        r["trade"].update(approved_by="gap_and_go_rule", setup="gap_and_go", hold_days=10, stop_loss_pct=15)
        return r

    def api(self, sells=(), position=None):
        api = Mock()
        api.request.side_effect = lambda path, *a, **k: (list(sells) if path.startswith("/orders?") else position)
        return api

    def stem(self):
        return plan(self.rec())["client_order_id"].removesuffix("-buy")

    def test_day_two_places_a_new_day_stop(self):
        now = datetime.fromisoformat("2026-12-08T10:00:00-05:00")
        cutoff = datetime.fromisoformat("2026-12-08T15:35:00-05:00")
        buy = {"status": "filled", "filled_qty": "0.5", "filled_avg_price": "200.00"}
        old = {"client_order_id": self.stem() + "-stop", "status": "expired", "filled_qty": "0"}
        with patch("examples.taylor_auto.order_by_id", return_value=buy), \
                patch("examples.taylor_auto.sell", return_value={"status": "accepted"}) as sell:
            report = reconcile_held(self.api([old]), self.rec(), now, cutoff)
        self.assertEqual(report["status"], "protected")
        self.assertEqual(sell.call_args.args[3], self.stem() + "-stop-20261208")
        self.assertEqual(sell.call_args.kwargs, {"type": "stop", "stop_price": "170.00"})

    def test_not_due_after_the_close_is_just_held(self):
        now = datetime.fromisoformat("2026-12-08T16:30:00-05:00")
        buy = {"status": "filled", "filled_qty": "0.5", "filled_avg_price": "200.00"}
        with patch("examples.taylor_auto.order_by_id", return_value=buy):
            report = reconcile_held(self.api(), self.rec(), now, now, market_open=False)
        self.assertEqual(report["status"], "held")

    def test_not_due_near_the_close_keeps_the_stop(self):
        cutoff = datetime.fromisoformat("2026-12-08T15:35:00-05:00")
        buy = {"status": "filled", "filled_qty": "0.5", "filled_avg_price": "200.00"}
        stop = {"client_order_id": self.stem() + "-stop-20261208", "status": "accepted", "filled_qty": "0"}
        with patch("examples.taylor_auto.order_by_id", return_value=buy), \
                patch("examples.taylor_auto.sell") as sell:
            report = reconcile_held(self.api([stop]), self.rec(), cutoff, cutoff)
        self.assertEqual(report["status"], "protected")
        sell.assert_not_called()

    def test_last_session_sells_at_the_close(self):
        cutoff = datetime.fromisoformat("2026-12-08T15:35:00-05:00")
        buy = {"status": "filled", "filled_qty": "0.5", "filled_avg_price": "200.00"}
        stop = {"client_order_id": self.stem() + "-stop-20261208", "status": "accepted", "filled_qty": "0"}
        with patch("examples.taylor_auto.order_by_id", return_value=buy), \
                patch("examples.taylor_auto.cancel", return_value={**stop, "status": "canceled"}), \
                patch("examples.taylor_auto.sell") as sell:
            report = reconcile_held(self.api([stop]), self.rec(), cutoff, cutoff, exit_due=True)
        self.assertEqual(report["status"], "exit_working")
        self.assertEqual((str(sell.call_args.args[2]), sell.call_args.kwargs), ("0.5", {"type": "market"}))

    def test_closed_after_a_stop_on_an_earlier_day(self):
        now = datetime.fromisoformat("2026-12-10T10:00:00-05:00")
        buy = {"status": "filled", "filled_qty": "0.5", "filled_avg_price": "200.00"}
        stop = {"client_order_id": self.stem() + "-stop-20261209", "status": "filled", "filled_qty": "0.5",
                "filled_avg_price": "170.00"}
        with patch("examples.taylor_auto.order_by_id", return_value=buy):
            report = reconcile_held(self.api([stop]), self.rec(), now, now)
        self.assertEqual((report["status"], report["pnl_usd"]), ("closed", -15.0))

    def test_holdings_are_managed_and_count_against_the_budget(self):
        now = datetime.fromisoformat("2026-12-09T10:00:00-05:00")
        held = self.rec()
        new = approved_round()
        new["run_id"], new["trade"] = "NEW-test", {**new["trade"], "symbol": "NEW"}
        new["rules"] = {"budget_usd": 150, "max_position_usd": 100}
        api = Mock()
        api.request.side_effect = lambda path, *a, **k: ([{"symbol": "XYZ"}] if path == "/positions" else [])
        chosen = choose_records(api, [new], now, holdings=[held])
        self.assertEqual([r["run_id"] for r in chosen], ["XYZ-test"])  # $97.50 held + $97.50 new > $150 budget
        new["rules"]["budget_usd"] = 200
        chosen = choose_records(api, [new], now, holdings=[held])
        self.assertEqual([r["run_id"] for r in chosen], ["XYZ-test", "NEW-test"])


class HoldingFilesTests(unittest.TestCase):
    def test_finished_holdings_are_dropped(self):
        import json
        import tempfile
        from pathlib import Path
        from examples.taylor_auto import load_holdings
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "paper" / "holding").mkdir(parents=True)
            for rid in ("A-test", "B-test"):
                (root / "paper" / "holding" / f"{rid}.json").write_text(json.dumps({"run_id": rid}))
            (root / "paper" / "A-test.json").write_text("{}")
            self.assertEqual([h["run_id"] for h in load_holdings(root)], ["B-test"])
            self.assertFalse((root / "paper" / "holding" / "A-test.json").exists())


class CoreAndSlackFixTests(unittest.TestCase):
    """2026-12-10: the SPY core's own buy (taylor-core-...-buy) stopped every later tick; SNPS never filled."""

    def test_core_buy_is_not_an_unknown_trade(self):
        now = datetime.fromisoformat("2026-12-10T14:36:00-05:00")
        rec = approved_round()
        rec["rules"] = {"budget_usd": 1500, "max_position_usd": 500}
        orders = [{"client_order_id": plan(rec)["client_order_id"]},
                  {"client_order_id": "taylor-core-202612101308-buy"}]
        api = Mock()
        api.request.side_effect = lambda path, *a, **k: orders if path.startswith("/orders?") else []
        self.assertEqual(choose_records(api, [rec], now, allow_entry=False), [rec])

    def test_setup_limit_sits_above_the_close(self):
        rec = approved_round()
        rec["trade"].update(limit_slack_pct=3, qty=0.4)
        self.assertEqual(plan(rec)["limit_price"], "200.85")
        rec["trade"]["limit_slack_pct"] = 9
        with self.assertRaisesRegex(PaperError, "slack"):
            plan(rec)


class ExitRetryTests(unittest.TestCase):
    def test_sell_waits_for_a_just_canceled_stop_to_leave_the_open_list(self):
        from examples import taylor_auto
        api = Mock()
        listed = [[{"client_order_id": "taylor-x-stop"}], [{"client_order_id": "taylor-x-stop"}], []]

        def request(path, payload=None, **k):
            if path.startswith("/positions/"):
                return {"side": "long", "qty": "1"}
            if path.startswith("/orders?"):
                return listed.pop(0)
            return {"client_order_id": payload["client_order_id"], "status": "new"}
        api.request.side_effect = request
        pauses = []
        with patch.object(taylor_auto, "RETRY_PAUSE", pauses.append):
            order = taylor_auto.sell(api, "MS", taylor_auto.Decimal("1"), "taylor-x-exit", type="market")
        self.assertEqual(order["client_order_id"], "taylor-x-exit")
        self.assertEqual(len(pauses), 2)

    def test_sell_still_refuses_when_an_order_stays_open(self):
        from examples import taylor_auto
        api = Mock()
        api.request.side_effect = lambda path, *a, **k: (
            {"side": "long", "qty": "1"} if path.startswith("/positions/") else [{"client_order_id": "other"}])
        with patch.object(taylor_auto, "RETRY_PAUSE", lambda s: None):
            with self.assertRaisesRegex(PaperError, "open order already exists"):
                taylor_auto.sell(api, "MS", taylor_auto.Decimal("1"), "taylor-x-exit", type="market")
