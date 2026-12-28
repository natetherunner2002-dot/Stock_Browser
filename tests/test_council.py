"""Tests for the council round (bull, bear, stats, yes/no vote, Taylor's risk rules). No model calls:
    python3 -m unittest discover -s tests
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from predictors import providers  # noqa: E402
from predictors.agents import AgentError  # noqa: E402
from predictors.cases import practice_cases  # noqa: E402
from predictors.council import (ARGUMENT_SCHEMA, BALLOT_SCHEMA, DEBATE_SCHEMA, RiskRules, StatsAgent,  # noqa: E402
                                Taylor, council_agents, referee_note, run_council_round, settle_council_round)
from predictors.ledger import Ledger  # noqa: E402
from predictors.providers import MockProvider  # noqa: E402
from predictors.schema import validate  # noqa: E402

SECRET_CLOSE = 123.4567


def case(cid="ACME", **outcome):
    c = next(x for x in practice_cases() if x["case_id"] == cid)
    c["outcome"] = {**c["outcome"], **outcome}
    return c


def stats_says(direction, probability=0.6, action=None):
    def fn(pub):
        last = pub["prior_closes_usd"][-1]
        r = {"up": 1.0, "down": -1.0, "flat": 0.0}[direction]
        return {"ticker": pub["ticker"], "horizon": pub["horizon"], "direction": direction,
                "forecast_usd": round(last * (1 + r / 100), 2), "expected_return_pct": r,
                "probability": probability, "expected_excess_return_pct": r, "supporting_evidence": ["test"],
                "contradicting_evidence": [], "assumptions": ["test"], "invalidation_conditions": ["test"],
                "action": action or ("abstain" if direction == "flat" else "buy" if r > 0 else "sell"),
                "summary": f"test {direction}"}
    return fn


def ballots(bull, bear):
    return {("Patrick", "ballot"): lambda ctx: {"vote": bull, "reason": "t"},
            ("Matthew", "ballot"): lambda ctx: {"vote": bear, "reason": "t"}}


def run(c=None, provider=None, stats=None, taylor=None):
    provider = provider or MockProvider()
    ledger, events = Ledger(), []
    # The classic gate/vote tests run without the coin-flip starter; UnfreezeTests cover it.
    r = run_council_round(c or case(), provider, ledger, events.append, run_id="t",
                          taylor=taylor or Taylor(RiskRules(starter_usd=0)),
                          stats_forecast=stats)
    return r, ledger, events, provider


class CouncilTests(unittest.TestCase):
    def test_full_round_is_recorded_and_ordered(self):
        r, ledger, events, _ = run()
        kinds = [x["kind"] for x in ledger.records()]
        for kind, n in (("prediction", 1), ("proposal", 1), ("argument", 2), ("gate", 1), ("vote", 3), ("trade", 1),
                        ("outcome", 1), ("review", 3)):
            self.assertEqual(kinds.count(kind), n, kind)
        self.assertTrue(ledger.verify())
        seq = {k: [x["seq"] for x in ledger.records(k)] for k in ("prediction", "proposal", "argument", "vote",
                                                                  "trade", "outcome")}
        self.assertLess(seq["prediction"][0], seq["proposal"][0])
        self.assertLess(seq["proposal"][0], min(seq["argument"]))
        self.assertLess(max(seq["argument"]), min(seq["vote"]))
        self.assertLess(max(seq["vote"]), seq["trade"][0])
        self.assertLess(seq["trade"][0], seq["outcome"][0])
        for a in r["arguments"].values():
            validate({k: v for k, v in a.items() if k != "made_at"}, ARGUMENT_SCHEMA)
        for v in r["votes"].values():
            validate(v, BALLOT_SCHEMA)
        self.assertEqual(r["arguments"]["Patrick"]["stance"], "for")
        self.assertEqual(r["arguments"]["Matthew"]["stance"], "against")

    def test_outcome_never_reaches_a_model_before_the_decision(self):
        _, _, _, provider = run(case(close_usd=SECRET_CLOSE))
        for req in provider.calls:
            if req.task in ("argue", "ballot"):
                self.assertNotIn(str(SECRET_CLOSE), req.prompt + json.dumps(req.context))

    def test_bear_sees_bull_only_at_the_vote(self):
        _, _, _, provider = run()
        argue = [r for r in provider.calls if r.task == "argue"]
        self.assertNotIn("other", argue[1].context)
        ballot = next(r for r in provider.calls if r.task == "ballot" and r.agent == "Matthew")
        self.assertEqual(ballot.context["other"]["stance"], "for")

    def test_two_of_three_passes(self):
        r, _, _, _ = run(provider=MockProvider(ballots("yes", "no")), stats=stats_says("up"))
        self.assertTrue(r["passed"])
        self.assertEqual(r["votes"]["Clayton"]["vote"], "yes")
        self.assertEqual(r["trade"]["side"], "BUY")
        self.assertEqual(r["outcome"]["taylor_pnl_usd"], 3.0)

    def test_risk_sizing_resizes_a_passed_trade(self):
        from predictors.council import RiskRules, Taylor
        taylor = Taylor(rules=RiskRules(budget_usd=1500, max_position_usd=500, min_position_usd=50, risk_sizing=True))
        r, ledger, events, _ = run(provider=MockProvider(ballots("yes", "no")), stats=stats_says("up"), taylor=taylor)
        self.assertTrue(r["trade"])
        self.assertIn("risk-sized", r["trade"]["size_why"])
        self.assertTrue(50 <= r["trade"]["size_usd"] <= 500)
        self.assertIn("sizing", [x["kind"] for x in ledger.records()])
        self.assertEqual(taylor.cash_usd, round(1500 - r["trade"]["qty"] * r["trade"]["entry_usd"], 2))

    def test_one_of_three_fails(self):
        r, ledger, events, _ = run(provider=MockProvider(ballots("yes", "no")), stats=stats_says("down"))
        self.assertFalse(r["passed"])
        self.assertIsNone(r["trade"])
        self.assertIn("vote failed", ledger.records("trade")[0]["data"]["skipped"])
        self.assertTrue(any(e.get("kind") == "skip" and "Vote 1-2" in e["text"] for e in events))
        self.assertFalse(any(e.get("status") == "open" for e in events))
        # Votes are still judged against what the trade would have made.
        self.assertFalse(r["scores"]["Matthew"]["vote_correct"])

    def test_clayton_votes_no_when_stats_abstain(self):
        v = StatsAgent(stats_says("up", 0.6, action="abstain")).ballot(
            stats_says("up", 0.6, action="abstain")(case()), {"side": "BUY"})
        self.assertEqual(v["vote"], "no")

    def test_risk_check_blocks_a_passed_vote(self):
        taylor = Taylor(RiskRules(max_position_usd=50, fractional_buys=False))  # ACME is $100, so 0 shares fit
        r, ledger, _, _ = run(provider=MockProvider(ballots("yes", "yes")), taylor=taylor)
        self.assertTrue(r["passed"])
        self.assertIsNone(r["trade"])
        self.assertIn("risk check failed", ledger.records("trade")[0]["data"]["skipped"])

    def test_fractional_buy_fits_expensive_stock(self):
        taylor = Taylor(RiskRules(max_position_usd=50))  # ACME is $100: buys half a share
        r, _, _, _ = run(provider=MockProvider(ballots("yes", "yes")), taylor=taylor)
        self.assertEqual(r["trade"]["qty"], 0.5)
        self.assertEqual(taylor.propose({**case(), "research": []}, stats_says("down")(case()))["qty"], 0)

    def test_daily_trade_limit(self):
        taylor = Taylor(RiskRules(max_trades_per_day=1))
        p = MockProvider(ballots("yes", "yes"))
        self.assertIsNotNone(run(provider=p, taylor=taylor)[0]["trade"])
        self.assertIsNone(run(provider=p, taylor=taylor)[0]["trade"])

    def test_stop_loss_caps_the_loss(self):
        t = Taylor()
        prop = {"side": "BUY", "qty": 1, "entry_usd": 100.0}
        self.assertEqual(t.pnl(prop, 80.0), -5.0)
        self.assertEqual(t.pnl({**prop, "side": "SELL"}, 80.0), 20.0)

    def test_no_proposal_when_research_neutral_and_stats_flat(self):
        r, ledger, events, _ = run(case("ORIN"), stats=stats_says("flat", 0.4))
        self.assertIsNone(r["proposal"])
        self.assertEqual(ledger.records("argument"), [])
        self.assertTrue(any(e.get("kind") == "skip" for e in events))

    def test_neutral_research_follows_stats(self):
        r, _, _, _ = run(case("ORIN"), stats=stats_says("down"))
        self.assertEqual(r["proposal"]["side"], "SELL")

    def test_wrong_stance_is_rejected(self):
        def flipped(ctx):
            return {**providers.mock_argue(ctx), "stance": "for"}
        bull, bear, _ = council_agents(MockProvider({("Matthew", "argue"): flipped}))
        pub = {k: v for k, v in case().items() if k != "outcome"}
        stats = stats_says("up")(pub)
        prop = Taylor().propose(pub, stats)
        with self.assertRaisesRegex(AgentError, "stance"):
            bear.argue(pub, prop, stats)

    def test_tower_events_show_arguments_and_votes(self):
        _, _, events, _ = run()
        for name in ("Patrick", "Matthew", "Clayton"):
            self.assertTrue(any(e.get("agent") == name and e.get("vote") in ("yes", "no") for e in events), name)
            self.assertTrue(any(e.get("agent") == name and e.get("kind") == "review" for e in events), name)
        self.assertTrue(any(e.get("agent") == "Patrick" and "Bull case" in (e.get("call") or "") for e in events))
        self.assertTrue(any(e.get("agent") == "Taylor" and e.get("kind") == "proposal" for e in events))


    def test_gate_stops_the_vote_when_too_few_are_confident(self):
        unsure = {("Patrick", "argue"): lambda ctx: {**providers.mock_argue(ctx), "worth_voting": False,
                                                     "pass_reason": "rumor only"},
                  **ballots("yes", "yes")}
        r, ledger, events, provider = run(provider=MockProvider(unsure), stats=stats_says("up", 0.4, "abstain"))
        self.assertEqual(r["votes"], {})
        self.assertIsNone(r["trade"])
        self.assertFalse(any(c.task == "ballot" for c in provider.calls))
        self.assertIn("not enough confidence", ledger.records("trade")[0]["data"]["skipped"])
        self.assertTrue(any(e.get("agent") == "Patrick" and e.get("kind") == "pass" and "rumor only" in e["text"]
                            for e in events))
        self.assertTrue(any(e.get("agent") == "Taylor" and "No vote, no trade" in e.get("text", "") for e in events))
        self.assertIn("vote_correct", r["scores"]["Patrick"])  # still reviewed on the gate call

    def test_low_confidence_counts_as_a_pass(self):
        low = {("Matthew", "argue"): lambda ctx: {**providers.mock_argue(ctx), "confidence": 0.2}}
        r, _, _, _ = run(provider=MockProvider(low), stats=stats_says("up"))
        self.assertFalse(r["gate"]["Matthew"]["worth_voting"])
        self.assertTrue(r["gate"]["Clayton"]["worth_voting"])
        self.assertTrue(r["votes"])  # Patrick + Clayton are 2 of 3, so it still goes to a vote

    def test_thin_case_is_stopped_by_the_gate(self):
        sys.path.insert(0, str(ROOT / "examples"))
        from council_round import thin_case
        r, _, _, _ = run(thin_case())
        self.assertEqual(r["votes"], {})



class ClaytonCallCountsTests(unittest.TestCase):
    """Nathaniel 2026-12-05: Clayton's buy/sell call counts as confident and as a yes, at his honest odds."""

    def stats(self, action, direction="up", p=0.42):
        return {"action": action, "direction": direction, "probability": p, "expected_return_pct": 0.3,
                "summary": "s"}

    def test_call_passes_gate_and_votes_yes(self):
        c = StatsAgent()
        self.assertTrue(c.screen(self.stats("buy"))[0])
        self.assertEqual(c.ballot(self.stats("buy"), {"side": "BUY"})["vote"], "yes")

    def test_abstain_or_other_side_is_no(self):
        c = StatsAgent()
        self.assertFalse(c.screen(self.stats("abstain"))[0])
        self.assertEqual(c.ballot(self.stats("abstain"), {"side": "BUY"})["vote"], "no")
        self.assertEqual(c.ballot(self.stats("buy"), {"side": "SELL"})["vote"], "no")


class RiskRulesFromEnvTests(unittest.TestCase):
    def test_account_size_from_env(self):
        from unittest.mock import patch
        from predictors.council import RiskRules, Taylor
        with patch.dict("os.environ", {"TAYLOR_BUDGET_USD": "12000", "TAYLOR_MAX_POSITION_USD": "2000"}):
            r = RiskRules.from_env()
        self.assertEqual((r.budget_usd, r.max_position_usd, r.stop_loss_pct, r.max_trades_per_day), (12000, 2000, 5.0, 5))
        self.assertEqual(Taylor(rules=r).cash_usd, 12000)
        with patch.dict("os.environ", {"TAYLOR_BUDGET_USD": "", "TAYLOR_MAX_POSITION_USD": ""}):
            self.assertEqual(RiskRules.from_env(), RiskRules())
        for bad in ({"TAYLOR_MAX_POSITION_USD": "-5"}, {"TAYLOR_BUDGET_USD": "100", "TAYLOR_MAX_POSITION_USD": "500"}):
            with patch.dict("os.environ", bad), self.assertRaises(ValueError):
                RiskRules.from_env()


class RiskSizingTests(unittest.TestCase):
    def setUp(self):
        from predictors.council import RiskRules, Taylor
        self.Taylor = Taylor
        self.rules = RiskRules(budget_usd=1500, max_position_usd=500, min_position_usd=50, risk_sizing=True)
        self.proposal = {"symbol": "XYZ", "side": "BUY", "qty": 1, "entry_usd": 100.0, "horizon": "h", "why": "w",
                         "stop_loss_pct": 5.0}

    def case(self, daily_move):
        closes, price = [], 100.0
        for i in range(30):
            price *= 1 + (daily_move if i % 2 else -daily_move)
            closes.append(round(price, 4))
        return {"prior_closes_usd": closes}

    def test_sure_unanimous_calm_trade_gets_the_most(self):
        p = self.Taylor(rules=self.rules).size_by_risk(self.proposal, self.case(0.005), [0.85, 0.8, 0.9], 3)
        self.assertEqual(p["size_usd"], 500)
        self.assertAlmostEqual(p["qty"], 5.0)

    def test_iffy_split_jumpy_trade_gets_the_least(self):
        p = self.Taylor(rules=self.rules).size_by_risk(self.proposal, self.case(0.06), [0.52, 0.5], 2)
        self.assertEqual(p["size_usd"], 50)

    def test_middle_and_cash_limit(self):
        t = self.Taylor(rules=self.rules)
        mid = t.size_by_risk(self.proposal, self.case(0.005), [0.65, 0.65], 2)
        self.assertTrue(50 < mid["size_usd"] < 500)
        t.cash_usd = 120
        self.assertLessEqual(t.size_by_risk(self.proposal, self.case(0.005), [0.9, 0.9, 0.9], 3)["size_usd"], 120)

    def test_off_by_default(self):
        from predictors.council import RiskRules
        p = self.Taylor(rules=RiskRules()).size_by_risk(self.proposal, self.case(0.005), [0.9], 3)
        self.assertIs(p, self.proposal)


class DebateTests(unittest.TestCase):
    """Nathaniel 2026-12-07: a short debate before the vote (Matthew rebuts, Patrick answers, Matthew's last word)."""

    def debate_run(self, turns=3, provider=None, c=None, stats=None, defer=False):
        provider = provider or MockProvider()
        ledger, events = Ledger(), []
        cc = c or case(close_usd=SECRET_CLOSE)
        if defer:
            cc = {k: v for k, v in cc.items() if k != "outcome"}
        r = run_council_round(cc, provider, ledger, events.append, run_id="d", debate_turns=turns,
                              taylor=Taylor(RiskRules(starter_usd=0)),
                              stats_forecast=stats or stats_says("up"), defer_outcome=defer)
        return r, ledger, events, provider

    def test_off_by_default(self):
        r, ledger, _, provider = run()
        self.assertEqual(r["debate"], [])
        self.assertFalse(ledger.records("debate"))
        self.assertFalse(any(c.task == "debate" for c in provider.calls))

    def test_three_turns_in_order_before_the_vote(self):
        r, ledger, events, provider = self.debate_run()
        self.assertEqual([(t["speaker"], t["to"], t["kind"]) for t in r["debate"]],
                         [("Matthew", "Patrick", "rebuttal"), ("Patrick", "Matthew", "answer"),
                          ("Matthew", "Patrick", "final word")])
        for t in r["debate"]:
            validate({k: t[k] for k in ("reply", "answers_point", "probability", "changed_mind")}, DEBATE_SCHEMA)
        seq = lambda k: [x["seq"] for x in ledger.records(k)]
        self.assertLess(max(seq("gate")), min(seq("debate")))
        self.assertLess(max(seq("debate")), min(seq("vote")))
        self.assertEqual(len(ledger.records("referee")), 2)
        self.assertTrue(ledger.verify())
        # Each turn sees the earlier turns; ballots see the whole debate.
        turns = [c for c in provider.calls if c.task == "debate"]
        self.assertEqual([len(c.context["transcript"]) for c in turns], [0, 1, 2])
        for b in (c for c in provider.calls if c.task == "ballot"):
            self.assertIn("The debate before the vote", b.prompt)
            self.assertIn("debate_probability", b.context)
        # The towers get a readable back-and-forth plus Clayton's referee notes.
        notes = [e for e in events if e.get("type") == "note" and e.get("kind") == "debate"]
        self.assertEqual(len(notes), 3)
        self.assertTrue(notes[0]["text"].startswith("Matthew → Patrick, rebuttal (1/3)"))
        self.assertEqual(sum(1 for e in events if e.get("type") == "note" and e.get("kind") == "referee"
                             and e["agent"] == "Clayton"), 2)

    def test_outcome_never_reaches_the_debate(self):
        _, _, _, provider = self.debate_run()
        for req in provider.calls:
            if req.task == "debate":
                self.assertNotIn(str(SECRET_CLOSE), req.prompt + json.dumps(req.context))

    def test_turns_are_capped(self):
        self.assertEqual(len(self.debate_run(turns=1)[0]["debate"]), 1)
        self.assertEqual(len(self.debate_run(turns=9)[0]["debate"]), 3)

    def test_no_debate_when_the_gate_stops_the_vote(self):
        sys.path.insert(0, str(ROOT / "examples"))
        from council_round import thin_case
        r, _, _, provider = self.debate_run(c=thin_case(), stats=stats_says("up", 0.4, "abstain"))
        self.assertEqual(r["debate"], [])
        self.assertFalse(any(c.task == "debate" for c in provider.calls))

    def test_bad_turn_ends_the_debate_but_the_vote_goes_on(self):
        bad = MockProvider({("Patrick", "debate"): lambda ctx: {"reply": ""}})
        r, _, events, _ = self.debate_run(provider=bad)
        self.assertEqual(len(r["debate"]), 1)
        self.assertEqual(len(r["votes"]), 3)
        self.assertTrue(any(e.get("kind") == "debate" and "debate ends here" in e["text"] for e in events))

    def test_debate_kept_in_pending_and_settled_records(self):
        r, ledger, _, _ = self.debate_run(defer=True)
        self.assertEqual(r["status"], "pending")
        self.assertEqual(len(r["debate"]), 3)
        done = settle_council_round(json.loads(json.dumps(r)), {"close_usd": 103.0}, MockProvider(), ledger)
        self.assertEqual(len(done["debate"]), 3)

    def test_referee_sides_with_the_numbers(self):
        prop = {"side": "BUY"}
        odds = {"Patrick": 0.6, "Matthew": 0.4}
        s = {"direction": "up", "action": "buy", "expected_return_pct": 0.5, "probability": 0.45}
        self.assertIn("back Patrick's side", referee_note(s, prop, odds))
        self.assertIn("back Matthew's side", referee_note({**s, "direction": "down", "action": "sell"}, prop, odds))
        self.assertIn("too weak", referee_note({**s, "action": "abstain"}, prop, odds))


if __name__ == "__main__":
    unittest.main()


def odds(bull_p, bear_p, worth=True):
    """Patrick and Matthew argue with fixed odds (and are, or are not, confident enough for the gate)."""
    def make(p):
        return lambda ctx: {**providers.mock_argue(ctx), "probability": p, "worth_voting": worth,
                            "confidence": 0.7 if worth else 0.3, "pass_reason": "" if worth else "thin"}
    return {("Patrick", "argue"): make(bull_p), ("Matthew", "argue"): make(bear_p)}


def setup_case(name):
    c = case()
    c["setup"] = {"name": name, "hold_days": 10, "volume_x": 3.0, "why": f"{name}: test setup"}
    return c


class UnfreezeTests(unittest.TestCase):
    """Nate 2026-12-08: no Patrick veto on gap-and-go, Patrick's yes passes a breakout, $50 starters on coin flips."""

    def taylor(self, **kw):
        return Taylor(RiskRules(**{"budget_usd": 1500, "max_position_usd": 500, **kw}))

    def test_gap_and_go_goes_ahead_over_two_no_votes(self):
        p = MockProvider({**odds(0.3, 0.3, worth=False), **ballots("no", "no")})
        r, ledger, events, provider = run(setup_case("gap_and_go"), p, stats_says("down"), self.taylor(starter_usd=0))
        self.assertTrue(r["passed"])
        self.assertEqual(r["trade"]["approved_by"], "gap_and_go_rule")
        self.assertEqual(r["trade"]["side"], "BUY")
        self.assertEqual(r["trade"]["hold_days"], 10)
        self.assertEqual(r["trade"]["stop_loss_pct"], 15.0)
        self.assertEqual(r["trade"]["limit_slack_pct"], 3.0)
        self.assertEqual(len(r["votes"]), 3)  # the vote still happens, for learning
        self.assertTrue(any(c.task == "ballot" for c in provider.calls))
        # Same risk as a full-size 5%-stop trade: $500 x 5% / 15% = $166.67 at most.
        self.assertLessEqual(r["trade"]["qty"] * r["trade"]["entry_usd"], 166.67)
        self.assertTrue(all(ok for _, ok in r["risk_checks"]))

    def test_setup_rules_can_be_turned_off(self):
        p = MockProvider({**odds(0.3, 0.3), **ballots("no", "no")})
        r, *_ = run(setup_case("gap_and_go"), p, stats_says("down"), self.taylor(setup_rules=False, starter_usd=0))
        self.assertIsNone(r["trade"])

    def test_patrick_alone_passes_a_breakout(self):
        p = MockProvider({**odds(0.6, 0.3), **ballots("yes", "no")})
        r, *_ = run(setup_case("breakout"), p, stats_says("down"), self.taylor(starter_usd=0))
        self.assertEqual(r["trade"]["approved_by"], "patrick_breakout")

    def test_breakout_without_patrick_is_skipped(self):
        p = MockProvider({**odds(0.3, 0.3), **ballots("no", "yes")})
        r, *_ = run(setup_case("breakout"), p, stats_says("down"), self.taylor(starter_usd=0))
        self.assertIsNone(r["trade"])

    def test_breakout_without_patrick_gets_a_setup_starter(self):
        # Nate 2026-12-14: loosen the vote; a tested setup whose vote failed still trades small, to learn from.
        p = MockProvider({**odds(0.3, 0.3), **ballots("no", "yes")})
        r, *_ = run(setup_case("breakout"), p, stats_says("down"), self.taylor())
        self.assertEqual(r["trade"]["approved_by"], "starter")
        self.assertLessEqual(r["trade"]["qty"] * r["trade"]["entry_usd"], 50)
        self.assertTrue(all(ok for _, ok in r["risk_checks"]))

    def test_coin_flip_gets_a_50_dollar_starter(self):
        p = MockProvider({**odds(0.5, 0.45, worth=False), **ballots("yes", "no")})
        r, ledger, events, _ = run(case(), p, stats_says("down"), self.taylor())
        self.assertEqual(r["trade"]["approved_by"], "starter")
        self.assertLessEqual(r["trade"]["qty"] * r["trade"]["entry_usd"], 50)
        self.assertEqual(r["trade"]["hold_days"], 1)
        self.assertTrue(all(ok for _, ok in r["risk_checks"]))
        self.assertEqual(r["trade"]["limit_slack_pct"], 1.0)  # a limit at the decision price often never fills
        self.assertTrue(ledger.records("gate_override"))

    def test_no_starter_when_the_odds_are_poor(self):
        p = MockProvider({**odds(0.4, 0.3), **ballots("yes", "no")})
        r, *_ = run(case(), p, stats_says("down"), self.taylor())
        self.assertIsNone(r["trade"])

    def test_starters_are_capped_per_day(self):
        t = self.taylor(max_starters_per_day=1)
        p = MockProvider({**odds(0.55, 0.5), **ballots("no", "no")})
        first, *_ = run(case(), p, stats_says("down"), t)
        second, *_ = run(case(), p, stats_says("down"), t)
        self.assertEqual(first["trade"]["approved_by"], "starter")
        self.assertIsNone(second["trade"])

    def test_a_passed_vote_is_not_shrunk_to_a_starter(self):
        p = MockProvider({**odds(0.6, 0.55), **ballots("yes", "yes")})
        r, *_ = run(case(), p, stats_says("up"), self.taylor())
        self.assertEqual(r["trade"]["approved_by"], "vote")

    def test_env_settings(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"TAYLOR_STARTER_USD": "0", "TAYLOR_SETUP_RULES": "off",
                                          "TAYLOR_SETUP_STOP_PCT": "12"}):
            r = RiskRules.from_env()
        self.assertEqual((r.starter_usd, r.setup_rules, r.setup_stop_pct), (0, False, 12))

    def test_every_model_agent_hears_the_million_dollar_goal(self):
        from predictors.agents import COMMON
        from predictors.council import DebateAgent
        self.assertIn("$1,000,000", COMMON)
        self.assertIn("$1,000,000", DebateAgent("Patrick", MockProvider()).system)
        self.assertIn("risk rules", COMMON)


class SetupDetectTests(unittest.TestCase):
    def bars(self, n=260, last=None):
        out = [(f"d{i:03d}", 100.0, 101.0, 99.0, 100.0 + (i % 5) * 0.1, 300_000.0) for i in range(n - 1)]
        return out + [last or ("d999", 100.0, 101.0, 99.0, 100.2, 300_000.0)]

    def test_gap_and_go(self):
        from predictors.setups import detect
        s = detect(self.bars(last=("d999", 106.0, 110.0, 105.0, 108.0, 1_000_000.0)))
        self.assertEqual(s["name"], "gap_and_go")
        self.assertEqual(s["hold_days"], 10)

    def test_gap_that_fades_is_not_gap_and_go(self):
        from predictors.setups import detect
        s = detect(self.bars(last=("d999", 106.0, 107.0, 101.0, 102.0, 1_000_000.0)))
        self.assertNotEqual((s or {}).get("name"), "gap_and_go")

    def test_breakout(self):
        from predictors.setups import detect
        s = detect(self.bars(last=("d999", 100.5, 103.0, 100.4, 102.5, 600_000.0)))
        self.assertEqual(s["name"], "breakout")

    def test_quiet_day_and_illiquid_stock(self):
        from predictors.setups import detect
        self.assertIsNone(detect(self.bars()))
        thin = [(d, o, h, l, c, v / 100) for d, o, h, l, c, v in
                self.bars(last=("d999", 106.0, 110.0, 105.0, 108.0, 1_000_000.0))]
        self.assertIsNone(detect(thin))
