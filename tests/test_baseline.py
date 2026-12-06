import unittest
from dataclasses import asdict

from predictors.baseline import decide_baseline, settle_baseline
from predictors.council import RiskRules, StatsAgent, Taylor


class BaselineTest(unittest.TestCase):
    case = {"ticker": "XYZ", "prior_closes_usd": [50.0], "horizon": "next close",
            "research": [{"finding": "Company misses estimates and cuts guidance"}]}
    stats = {"direction": "up", "action": "buy", "expected_return_pct": 1.0,
             "probability": 0.60, "summary": "Test forecast"}

    def test_follows_clayton_and_ignores_opposing_headline(self):
        rules = RiskRules(max_trades_per_day=1)
        shadow, council = Taylor(rules), Taylor(rules)
        first = decide_baseline(self.case, self.stats, StatsAgent(), shadow)
        self.assertTrue(first["trade"])
        self.assertEqual(first["proposal"]["side"], "BUY")
        second = decide_baseline(self.case, self.stats, StatsAgent(), shadow)
        self.assertFalse(second["trade"])
        self.assertIn("trades today", second["reason"])
        self.assertEqual(council.trades_today, 0)

    def test_abstention_is_a_zero_pnl_skip(self):
        decision = decide_baseline(self.case, {**self.stats, "action": "abstain"}, StatsAgent(), Taylor())
        self.assertFalse(decision["trade"])
        comparison = settle_baseline(decision, asdict(RiskRules()), {"taylor_pnl_usd": 5}, True)
        self.assertEqual(comparison["baseline_pnl_usd"], 0.0)
        self.assertEqual(comparison["council_minus_baseline_usd"], 5.0)

    def test_settlement_uses_session_open_and_council_skip_is_zero(self):
        decision = decide_baseline(self.case, self.stats, StatsAgent(), Taylor())
        comparison = settle_baseline(decision, asdict(RiskRules()), {"open_usd": 51, "close_usd": 53}, False)
        self.assertEqual(comparison["baseline_pnl_usd"], 4.0)
        self.assertEqual(comparison["council_minus_baseline_usd"], -4.0)
