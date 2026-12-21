"""Failing agents ask for help, and Claude makes the final call."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import daily_round  # noqa: E402
from predictors import coach  # noqa: E402
from predictors.claude_provider import SpendCapError  # noqa: E402
from predictors.council import RiskRules, Taylor, council_agents, run_council_round, settle_council_round  # noqa: E402
from predictors.ledger import Ledger  # noqa: E402
from predictors.providers import MockProvider  # noqa: E402
from taylor_paper import PaperError, approved  # noqa: E402
from test_council import ballots, case, stats_says  # noqa: E402
from test_daily_round import FakeData  # noqa: E402

FAILING = {"Patrick": "my weekly grade is D", "Clayton": "I got 4 of my last 5 calls wrong",
           "Taylor": "our last 9 trades lost $5.00 in total"}


def claude_says(ruling):
    return MockProvider({("Claude", "ruling"): lambda ctx: {
        "ruling": ruling, "probability": 0.6, "reason": "Because of the evidence.",
        "advice": {"Patrick": "Name the source first.", "Matthew": "", "Clayton": "", "Taylor": ""}}})


def play(votes, ruling="go", failing=FAILING, claude=None, taylor=None, stats="up", settle=False):
    provider, ledger, events = MockProvider(ballots(*votes)), Ledger(), []
    c = case()
    outcome = c.pop("outcome")
    agents = council_agents(provider, stats_says(stats))
    if "Patrick" in failing:
        agents[0].help = coach.help_block(failing["Patrick"])
    claude = claude or claude_says(ruling)
    rec = run_council_round(c, provider, ledger, events.append, run_id="t", agents=agents, defer_outcome=True,
                            taylor=taylor or Taylor(RiskRules()), coach=coach.Coach(claude, failing))
    rec = json.loads(json.dumps(rec))  # as saved to disk
    if settle:
        rec = settle_council_round(rec, outcome, MockProvider(), ledger, events.append)
    return rec, ledger, claude, provider


def settled(day, agent=None, right=True, pnl=None, mode="claude"):
    return {"run_id": f"R{day}", "ticker": "ABC", "outcome": {"date": day, "taylor_pnl_usd": pnl},
            "learning": {"modes": {"Patrick": mode}}, "trade": {"id": 1} if pnl is not None else None,
            "scores": {agent: {"vote_correct": right}} if agent else {}}


class FailingTests(unittest.TestCase):
    def test_four_wrong_of_the_last_five(self):
        rows = [settled(f"2026-12-1{i}", "Patrick", right=i == 3) for i in range(5)]
        self.assertIn("4 of my last 5", coach.struggles(rows, {}, "2026-12-16")["Patrick"])
        rows[1]["scores"]["Patrick"]["vote_correct"] = True
        self.assertEqual(coach.struggles(rows, {}, "2026-12-16"), {})

    def test_mock_rounds_and_old_rounds_do_not_count(self):
        rows = [settled(f"2026-12-1{i}", "Patrick", right=False, mode="mock") for i in range(5)]
        self.assertEqual(coach.struggles(rows, {}, "2026-12-16"), {})
        rows = [settled(f"2026-12-1{i}", "Patrick", right=False) for i in range(5)]
        self.assertEqual(coach.struggles(rows, {}, "2027-01-20"), {})

    def test_weekly_grade(self):
        card = {"week_ending": "2026-12-12", "agents": {"Clayton": {"grade": "D"}, "Patrick": {"grade": "B"},
                                                        "Matthew": {"grade": "I"}}}
        self.assertEqual(coach.struggles([], card, "2026-12-16"), {"Clayton": "my weekly grade is D"})

    def test_team_is_failing_while_its_trades_lose_money(self):
        rows = [settled(f"2026-12-1{i}", pnl=-1.0) for i in range(5)]
        self.assertIn("lost $5.00", coach.struggles(rows, {}, "2026-12-16")["Taylor"])
        rows[0]["outcome"]["taylor_pnl_usd"] = 6.0
        self.assertEqual(coach.struggles(rows, {}, "2026-12-16"), {})


class FinalCallTests(unittest.TestCase):
    def test_nobody_failing_means_no_question_and_no_call(self):
        rec, ledger, claude, provider = play(("yes", "yes"), "no_go", failing={})
        self.assertEqual((claude.calls, rec["ruling"], rec["trade"]["approved_by"]), ([], None, "vote"))
        self.assertNotIn("help_question", rec["arguments"]["Patrick"])

    def test_no_go_stops_an_approved_trade(self):
        rec, *_ = play(("yes", "yes"), "no_go")
        self.assertIsNone(rec["trade"])
        self.assertFalse(rec["passed"])
        self.assertEqual(rec["ruling"]["team_approved_by"], "vote")

    def test_go_keeps_an_approved_trade_as_it_was(self):
        with_claude, without = play(("yes", "yes"))[0], play(("yes", "yes"), failing={})[0]
        self.assertEqual(with_claude["trade"]["qty"], without["trade"]["qty"])
        self.assertEqual(with_claude["trade"]["approved_by"], "vote")

    def test_go_on_a_failed_vote_buys_only_a_starter(self):
        rec, *_ = play(("no", "no"), taylor=Taylor(RiskRules(starter_min_odds=0.99)))
        self.assertEqual(rec["trade"]["approved_by"], "claude")
        self.assertLessEqual(rec["trade"]["qty"] * rec["trade"]["entry_usd"], 50.01)
        self.assertEqual(approved(rec), "claude")

    def test_go_respects_the_starter_limit_and_risk_checks(self):
        full = Taylor(RiskRules())
        full.starters_today = full.rules.max_starters_per_day
        self.assertIsNone(play(("no", "no"), taylor=full)[0]["trade"])
        busy = Taylor(RiskRules(), trades_today=5)
        self.assertIsNone(play(("yes", "yes"), taylor=busy)[0]["trade"])

    def test_team_decision_stands_when_claude_is_unavailable(self):
        def broke(ctx):
            raise SpendCapError("limit")
        for reply in (broke, lambda ctx: "not json"):
            rec, *_ = play(("yes", "yes"), claude=MockProvider({("Claude", "ruling"): reply}))
            self.assertEqual(rec["trade"]["approved_by"], "vote")
            self.assertIn("team's own decision stands", " ".join(m["text"] for m in rec["chat"]))

    def test_asking_comes_before_the_votes_and_the_call_after(self):
        rec, _, claude, provider = play(("yes", "yes"))
        kinds = [m["kind"] for m in rec["chat"]]
        self.assertLess(kinds.index("help"), kinds.index("vote"))
        self.assertLess(max(i for i, k in enumerate(kinds) if k == "vote"), kinds.index("ruling"))
        ballot = next(c for c in provider.calls if c.task == "ballot")
        self.assertIn("I need help", ballot.prompt)
        self.assertIn("I need help", claude.calls[0].prompt)

    def test_outcome_never_reaches_claude(self):
        _, _, claude, _ = play(("yes", "yes"))
        self.assertNotIn("outcome", claude.calls[0].context["case"])

    def test_the_call_is_scored_next_to_the_team(self):
        rec, *_ = play(("yes", "yes"), "no_go", settle=True)
        won = rec["outcome"]["proposed_trade_pnl_usd"] > 0
        self.assertEqual((rec["ruling"]["right"], rec["ruling"]["team_right"]), (not won, won))
        self.assertEqual(coach.track_record([rec]), (int(not won), 1))

    def test_paper_pilot_rejects_a_trade_without_claudes_go(self):
        rec, *_ = play(("no", "no"), taylor=Taylor(RiskRules(starter_min_odds=0.99)))
        for ruling in (None, {"ruling": "no_go"}):
            with self.assertRaises(PaperError):
                approved({**rec, "ruling": ruling})
        voted, *_ = play(("yes", "yes"))
        with self.assertRaises(PaperError):
            approved({**voted, "ruling": {"ruling": "no_go"}})


class BudgetAndAdviceTests(unittest.TestCase):
    def test_week_cap_counts_only_claudes_calls_this_week_in_both_logs(self):
        with tempfile.TemporaryDirectory() as d:
            row = lambda at, agent, usd: json.dumps({"at": at, "agent": agent, "cost_usd": usd}) + "\n"  # noqa: E731
            Path(d, "claude_spend.jsonl").write_text(row("2026-12-22T12:00:00Z", "Claude", 0.7)
                                                     + row("2026-12-22T12:00:00Z", "Patrick", 5)
                                                     + row("2026-12-18T12:00:00Z", "Claude", 5))
            Path(d, "intraday_claude_spend.jsonl").write_text(row("2026-12-23T16:00:00Z", "Claude", 0.7))
            cap = coach.WeekCap(d, "claude_spend.jsonl", now=datetime(2026, 12, 23, 17, tzinfo=timezone.utc))
            self.assertAlmostEqual(cap.total_spent(), 1.4)
            cap.check(0.05)
            with self.assertRaises(SpendCapError):
                cap.check(0.15)

    def test_newest_advice_reaches_the_agent(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "pending").mkdir()
            for day, tip in (("2026-12-21", "old"), ("2026-12-22", "Name the source first.")):
                Path(d, "pending", f"{day}.json").write_text(json.dumps(
                    {"ruling": {"ticker": "ABC", "made_at": f"{day}T12:00:00Z", "advice": {"Patrick": tip}}}))
            self.assertIn("Name the source first.", coach.latest_advice(d, "Patrick", "2026-12-23"))
            self.assertEqual(coach.latest_advice(d, "Matthew", "2026-12-23"), "")
            self.assertEqual(coach.latest_advice(d, "Patrick", "2027-01-20"), "")

    def test_daily_round_asks_claude_only_when_paid_and_on(self):
        class Args:
            patrick, allow_spend = "claude", True
        with tempfile.TemporaryDirectory() as d:
            state = daily_round.State(d)
            self.assertIsNotNone(daily_round.make_coach_provider(Args, state, "claude_spend.jsonl"))
            with patch.dict("os.environ", {"CLAUDE_COACH": "off"}):
                self.assertIsNone(daily_round.make_coach_provider(Args, state, "claude_spend.jsonl"))
            Args.patrick = "mock"
            self.assertIsNone(daily_round.make_coach_provider(Args, state, "claude_spend.jsonl"))

    def test_daily_round_end_to_end(self):
        claude = claude_says("no_go")
        with tempfile.TemporaryDirectory() as d, \
                patch.object(daily_round, "make_coach_provider", return_value=claude), \
                patch.object(coach, "struggles", return_value=dict(FAILING)):
            claude.cap = type("Cap", (), {"run_spent": 0.04})()
            code = daily_round.main(["--state", d, "--tickers", "UPCO", "--pace", "0"], data=FakeData("2026-12-04"),
                                    now=datetime(2026, 12, 7, 12, 7, tzinfo=timezone.utc))
            self.assertEqual(code, 0)
            rec = json.loads(next(Path(d, "pending").glob("*.json")).read_text())
            self.assertEqual(bool(rec["votes"]), bool(claude.calls))
            if rec["votes"]:
                self.assertIsNone(rec["trade"])
            self.assertEqual(rec["arguments"]["Patrick"]["help_question"], "What do the numbers say about UPCO?")
            self.assertEqual(json.loads(Path(d, "costs.json").read_text())["by_day"]["2026-12-07"]["Claude"], 0.04)


if __name__ == "__main__":
    unittest.main()
