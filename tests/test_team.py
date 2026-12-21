"""The team board: shared task list, parallel free triage, the quality gate, split research, direct messages."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors import team  # noqa: E402
from predictors.chat import GroupChat  # noqa: E402


def case(ticker, setup=None, headline=None, drift=0.002):
    closes = [round(100 * (1 + drift) ** i, 2) for i in range(60)]
    research = []
    if headline:
        research.append({"agent": "Dillon", "ticker": ticker, "source": "Benzinga via Alpaca", "finding": headline,
                         "uncertainty": "Headline only.", "links": ["https://example.com/a"]})
    c = {"case_id": f"{ticker}-2026-12-14", "ticker": ticker, "as_of": "2026-12-14", "prior_closes_usd": closes[-3:],
         "price_history_usd": closes, "research": research}
    if setup:
        c["setup"] = {"name": setup, "why": f"{setup}: tested rule", "hold_days": 10, "volume_x": 3.0}
    return c


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.board = team.TeamBoard(self.tmp.name, "2026-12-15")

    def tearDown(self):
        self.tmp.cleanup()

    def test_blocked_task_waits_for_its_dependency(self):
        a = self.board.add("triage", "AAA", checker="Dillon")
        b = self.board.add("council", "AAA", priority=5, blocked_by=[a])
        self.assertEqual(self.board.claim("Patrick", kind="council"), None)
        self.assertEqual(self.board.claim("Dillon")["id"], a)
        self.board.complete(a, "Dillon", {"ok": True})
        self.assertEqual(self.board.claim("Patrick", kind="council")["id"], b)

    def test_each_task_is_claimed_once_under_contention(self):
        for i in range(30):
            self.board.add("triage", f"T{i}", checker="Clayton")
        got, lock = [], threading.Lock()

        def grab():
            while (t := self.board.claim("Clayton", kind="triage")) is not None:
                with lock:
                    got.append(t["id"])

        threads = [threading.Thread(target=grab) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(got), 30)
        self.assertEqual(len(set(got)), 30)

    def test_add_is_idempotent_per_checker(self):
        ids = {self.board.add("triage", "AAA", checker=w) for w in team.TRIAGERS}
        ids |= {self.board.add("triage", "AAA", checker=w) for w in team.TRIAGERS}
        self.assertEqual(len(ids), 3)


class TriageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.events = []
        self.cases = [case("FILL1"), case("FILL2"), case("NEWS", headline="NEWS beats estimates and raises guidance"),
                      case("BRK", setup="breakout"), case("GAP", setup="gap_and_go"),
                      case("DULL", headline="NEWS shares trade sideways")]

    def tearDown(self):
        self.tmp.cleanup()

    def run_board(self, top=3, explore=1):
        chat = GroupChat("board-2026-12-15", None, self.events.append, title="Team board")
        return team.morning_board(self.tmp.name, "2026-12-15", self.cases, top, self.events.append, chat=chat,
                                  explore_slots=explore, log=lambda m: None)

    def test_gate_sends_setups_then_news_and_skips_filler(self):
        board, chosen = self.run_board(top=3)
        self.assertEqual([c["ticker"] for c in chosen], ["GAP", "BRK", "NEWS"])
        self.assertEqual([c["team"]["lane"] for c in chosen], ["gap_and_go", "breakout", "news"])
        tasks = board.tasks()
        self.assertEqual(sum(t["kind"] == "triage" and t["status"] == "done" for t in tasks), 18)
        self.assertEqual({t["owner"] for t in tasks if t["kind"] == "triage"}, set(team.TRIAGERS))
        self.assertTrue(any(e.get("kind") == "board" and e.get("type") == "note" for e in self.events))

    def test_one_practice_round_when_slots_are_left(self):
        _, chosen = self.run_board(top=5, explore=1)
        lanes = [c["team"]["lane"] for c in chosen]
        self.assertEqual(lanes.count("explore"), 1)
        self.assertEqual(len(chosen), 4)
        self.assertEqual(chosen[-1]["ticker"], "FILL1")  # scan order breaks ties

    def test_rerun_same_day_keeps_the_findings(self):
        self.run_board(top=3)
        for c in self.cases:
            c.pop("team", None)
        _, chosen = self.run_board(top=3)
        self.assertEqual([c["ticker"] for c in chosen], ["GAP", "BRK", "NEWS"])

    def test_each_teammate_writes_only_its_own_file(self):
        board, _ = self.run_board(top=3)
        files = sorted(p.name for p in Path(self.tmp.name, "board").glob("2026-12-15-morning-*.json"))
        self.assertEqual(files, [f"2026-12-15-morning-{w}.json" for w in sorted(team.TRIAGERS)])
        for t in board.tasks():
            if t["kind"] == "triage":
                self.assertEqual(t["result"]["file"], f"2026-12-15-morning-{t['owner']}.json")

    def test_scorecard_compares_council_picks_with_skipped(self):
        for c in self.cases:
            c["as_of"] = "2026-12-14"
        self.run_board(top=3)

        class Data:
            def sessions_after(self, symbols, after_day, now=None):
                return {s: [("2026-12-15", 100.0, 102.0 if s in ("GAP", "BRK", "NEWS") else 99.0)] for s in symbols}
        cards = team.score_boards(self.tmp.name, Data(), "2026-12-16", log=lambda m: None)
        self.assertEqual(cards[0]["chosen_avg_pct"], 2.0)
        self.assertEqual(cards[0]["skipped_avg_pct"], -1.0)
        self.assertEqual(team.score_boards(self.tmp.name, Data(), "2026-12-16", log=lambda m: None), [])

    def test_routine_headline_is_not_news(self):
        f = team._dillon_check(case("X", headline="Analyst maintains Buy, raises price target"))
        self.assertFalse(f["news"])


class TeamworkTest(unittest.TestCase):
    def test_cameron_covers_only_stocks_dillon_has_nothing_on(self):
        self.assertFalse(team.cameron_needed(case("A", headline="A wins contract")))
        self.assertTrue(team.cameron_needed(case("B")))

    def test_direct_questions_go_to_the_right_teammate(self):
        posts = []
        say = lambda agent, text, to=None, kind="say": posts.append((agent, to, kind, text))  # noqa: E731
        args = {"Patrick": {"points": ["Volume and trend are strong into a 52-week high"], "risks": []},
                "Matthew": {"points": ["x"], "risks": ["Earnings next week could reverse the move"]}}
        qa = team.ask_teammates(case("BRK", setup="breakout"), args, say)
        self.assertEqual([(q["from"], q["to"]) for q in qa], [("Matthew", "Dillon"), ("Patrick", "Clayton")])
        self.assertIn("Tested breakout", qa[1]["answer"])
        self.assertEqual([p[2] for p in posts], ["ask", "answer", "ask", "answer"])

    def test_brief_states_output_recipients_context_and_history(self):
        import json
        with tempfile.TemporaryDirectory() as root:
            Path(root, "settled", "2026-12-10").mkdir(parents=True)
            Path(root, "settled", "2026-12-10", "r.json").write_text(json.dumps(
                {"case": {"ticker": "BRK", "as_of": "2026-12-09"}, "votes": {"Patrick": {"vote": "yes"}},
                 "trade": {"id": "x"}, "outcome": {"return_pct": 1.2, "trade_return_pct": 1.2}}))
            hist = team.stock_history(root, "BRK")
        c = case("BRK", setup="breakout")
        c["team"] = {"lane": "breakout", "why": "new high", "findings": {"Clayton": {"text": "up 3% in 5 days"}}}
        brief = team.team_brief(c, "Matthew", hist)
        for must in ("Your output:", "AGAINST", "Who reads it:", "Patrick", "breakout", "up 3% in 5 days",
                     "2026-12-09: Patrick yes; traded; stock +1.20%"):
            self.assertIn(must, brief)
        # a settled round as settle_council_round really saves it: no "case", just the ticker and case_id
        with tempfile.TemporaryDirectory() as root:
            Path(root, "settled", "2026-12-14").mkdir(parents=True)
            Path(root, "settled", "2026-12-14", "r.json").write_text(json.dumps(
                {"case_id": "BRK.B-2026-12-11", "ticker": "BRK.B", "votes": {}, "trade": None,
                 "outcome": {"return_pct": 0.41, "trade_return_pct": -1.37}}))
            self.assertEqual(team.stock_history(root, "BRK.B"), [
                "2026-12-11: no vote; no trade; stock +0.41% next session, the proposed trade -1.37%"])
            self.assertEqual(team.stock_history(root, "MSFT"), [])
        self.assertIn("none, first time", team.team_brief(case("NEW"), "Patrick", []))

    def test_team_mode_off_switch(self):
        with patch.dict(os.environ, {"TEAM_MODE": "off"}):
            self.assertFalse(team.enabled())
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TEAM_MODE", None)
            self.assertTrue(team.enabled())


class CouncilAskTest(unittest.TestCase):
    def test_answers_reach_the_chat_before_the_ballots(self):
        from predictors.cases import practice_cases
        from predictors.council import RiskRules, Taylor, run_council_round
        from predictors.ledger import Ledger
        from predictors.providers import MockProvider
        c = next(x for x in practice_cases() if x["case_id"] == "ACME")
        provider, ledger, events = MockProvider(), Ledger(), []
        r = run_council_round(c, provider, ledger, events.append, run_id="q", taylor=Taylor(RiskRules(starter_usd=0)),
                              ask=lambda pub, a, say: team.ask_teammates(pub, a, say))
        chat = [e for e in events if e.get("type") == "chat"]
        kinds = [e["kind"] for e in chat]
        self.assertIn("ask", kinds)
        self.assertIn("answer", kinds)
        self.assertLess(kinds.index("answer"), kinds.index("gate") if "gate" in kinds else kinds.index("pass"))
        self.assertTrue(ledger.records("team_qa"))
        if r["votes"]:
            self.assertLess(kinds.index("answer"), kinds.index("vote"))


if __name__ == "__main__":
    unittest.main()
