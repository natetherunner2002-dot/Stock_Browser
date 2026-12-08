"""Tests for the team group chat (predictors/chat.py and its use in the council round). No model calls:
    python3 -m unittest discover -s tests
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from predictors.chat import GroupChat  # noqa: E402
from predictors.council import run_council_round, settle_council_round  # noqa: E402
from predictors.ledger import Ledger  # noqa: E402
from predictors.providers import MockProvider  # noqa: E402
from test_council import SECRET_CLOSE, case, stats_says  # noqa: E402


def chat_round(defer=False, turns=3, **kw):
    provider, ledger, events = MockProvider(), Ledger(), []
    c = case(close_usd=SECRET_CLOSE)
    if defer:
        c = {k: v for k, v in c.items() if k != "outcome"}
    r = run_council_round(c, provider, ledger, events.append, run_id="room1", debate_turns=turns,
                          stats_forecast=stats_says("up"), defer_outcome=defer, **kw)
    return r, ledger, events, provider


class GroupChatTests(unittest.TestCase):
    def test_post_emits_a_chat_event(self):
        events = []
        chat = GroupChat("r1", "ACME", events.append, title="Test")
        chat.post("Taylor", "  hello   team ", to=["Patrick"], kind="open")
        self.assertEqual(events, [{"type": "chat", "agent": "Taylor", "id": "r1-chat-1", "room": "r1",
                                   "symbol": "ACME", "kind": "open", "text": "hello team", "to": ["Patrick"],
                                   "title": "Test"}])
        self.assertIsNone(chat.post("Taylor", "   "))

    def test_transcript_keeps_newest_when_long(self):
        chat = GroupChat("r1")
        for i in range(50):
            chat.post("Patrick", f"message {i} " + "x" * 200)
        t = chat.transcript(limit=1000)
        self.assertLessEqual(len(t), 1100)
        self.assertIn("message 49", t)
        self.assertTrue(t.startswith("(earlier messages cut)"))


class ChatInRoundTests(unittest.TestCase):
    def test_every_agent_speaks_in_one_room(self):
        r, _, events, _ = chat_round()
        chats = [e for e in events if e.get("type") == "chat"]
        self.assertEqual({e["room"] for e in chats}, {"room1"})
        speakers = {e["agent"] for e in chats}
        self.assertTrue({"Taylor", "Patrick", "Matthew", "Clayton"} <= speakers)
        self.assertTrue({e["agent"] for e in r["chat"]} >= speakers)
        kinds = [e["kind"] for e in chats]
        for k in ("open", "stats", "proposal", "case", "debate", "vote", "outcome", "review"):
            self.assertIn(k, kinds)
        self.assertLess(kinds.index("vote"), kinds.index("outcome"))
        self.assertEqual([m["seq"] for m in r["chat"]], list(range(1, len(r["chat"]) + 1)))

    def test_research_agents_post_their_findings(self):
        _, _, events, _ = chat_round()
        research = {e["agent"] for e in events if e.get("type") == "research"}
        posted = {e["agent"] for e in events if e.get("type") == "chat" and e["kind"] == "research"}
        self.assertEqual(research, posted)

    def test_models_read_the_chat_before_debating_and_voting(self):
        _, _, _, provider = chat_round()
        for req in provider.calls:
            if req.task in ("debate", "ballot"):
                self.assertIn("group chat", req.prompt)
                self.assertIn("I propose", req.prompt)
            if req.task == "argue":  # cases stay independent: nobody reads the chat before arguing
                self.assertNotIn("group chat", req.prompt)

    def test_outcome_never_reaches_the_chat_before_the_vote(self):
        _, _, _, provider = chat_round()
        for req in provider.calls:
            if req.task in ("debate", "ballot"):
                self.assertNotIn(str(SECRET_CLOSE), req.prompt + json.dumps(req.context))

    def test_settling_continues_the_same_room(self):
        r, ledger, events, _ = chat_round(defer=True)
        before = len(r["chat"])
        self.assertFalse(any(m["kind"] == "outcome" for m in r["chat"]))
        later = []
        done = settle_council_round(json.loads(json.dumps(r)), {"close_usd": 103.0}, MockProvider(), ledger,
                                    later.append)
        self.assertGreater(len(done["chat"]), before)
        new = [e for e in later if e.get("type") == "chat"]
        self.assertEqual({e["room"] for e in new}, {"room1"})
        self.assertEqual(new[0]["id"], f"room1-chat-{before + 1}")
        self.assertEqual(new[0]["kind"], "outcome")

    def test_chat_can_be_turned_off(self):
        r, _, events, provider = chat_round(group_chat=False)
        self.assertFalse(any(e.get("type") == "chat" for e in events))
        self.assertEqual(r["chat"], [])
        self.assertFalse(any("group chat" in req.prompt for req in provider.calls))


if __name__ == "__main__":
    unittest.main()
