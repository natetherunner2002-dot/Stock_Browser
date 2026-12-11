import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from predictors.ledger import Ledger
from predictors.paper_learning import ballot_guidance, broker_reviews


class PaperLearningTest(unittest.TestCase):
    def test_backing_target_uses_each_agents_record(self):
        ledger = Ledger()
        ledger.append("vote", "one", {"vote": "yes"}, agent="Patrick")
        ledger.append("vote", "two", {"vote": "no"}, agent="Matthew")
        self.assertIn("1 yes out of 1", ballot_guidance(ledger, "Patrick"))
        self.assertIn("0 yes out of 1", ballot_guidance(ledger, "Matthew"))

    def test_broker_feedback_waits_for_confirmed_exit_and_is_processed_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = SimpleNamespace(root=root, ledger=Ledger())
            paper = root / "paper"
            paper.mkdir()
            file = root / "settled" / "2026-12-08" / "round.json"
            file.parent.mkdir(parents=True)
            file.write_text(json.dumps({"ticker":"TEST", "run_id":"round", "outcome":{"date":"2026-12-08"},
                                        "arguments":{"Patrick":{}, "Matthew":{}},
                                        "votes":{"Patrick":{"vote":"yes"}, "Matthew":{"vote":"no"}},
                                        "learning":{"modes":{"Patrick":"claude", "Matthew":"openai"}}}))
            fill = paper / file.name
            fill.write_text(json.dumps({"status":"held"}))
            research = Mock(return_value={"items":[{"claim":"Unverified claim", "url":"https://example.com"}]})
            agents = [SimpleNamespace(name=name, review_call=Mock(return_value={"improvement_hypothesis":"test"}))
                      for name in ("Patrick", "Matthew")]
            with patch("predictors.paper_learning.council_agents", return_value=(*agents, None)):
                broker_reviews(state, research, object(), object(), Mock(), Mock())
                research.assert_not_called()
                fill.write_text(json.dumps({"status":"closed","qty":"1","entry_price":"10",
                                            "exit_price":"9","pnl_usd":-1}))
                broker_reviews(state, research, object(), object(), Mock(), Mock())
                broker_reviews(state, research, object(), object(), Mock(), Mock())
            research.assert_called_once()
            for agent in agents:
                agent.review_call.assert_called_once()
                self.assertIn("cameron_post_trade", agent.review_call.call_args.args[2])
            saved = json.loads(file.read_text())
            self.assertFalse(saved["post_trade_reviews"]["Patrick"]["vote_correct"])
            self.assertTrue(saved["post_trade_reviews"]["Matthew"]["vote_correct"])
