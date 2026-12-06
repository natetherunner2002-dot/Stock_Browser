import unittest
from datetime import datetime
from unittest.mock import Mock

from examples.taylor_paper import PaperError, execute, plan


def approved_round():
    return {
        "status": "pending", "passed": True, "run_id": "XYZ-test",
        "decided_at": "2026-12-07T12:07:00+00:00",
        "votes": {"Patrick": {"vote": "yes"}, "Clayton": {"vote": "yes"}},
        "risk_checks": [["size", True]],
        "rules": {"max_position_usd": 100},
        "trade": {"symbol": "XYZ", "qty": 0.5, "side": "BUY", "entry_usd": 195},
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
