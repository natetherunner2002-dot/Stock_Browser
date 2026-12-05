"""ClaudeProvider with a fake Anthropic client: no network, no spending."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from predictors.agents import default_agents
from predictors.cases import practice_cases
from predictors.claude_provider import (ClaudeError, ClaudeProvider, RoutedProvider, SpendCap, SpendCapError,
                                        api_schema, estimate_cost)
from predictors.ledger import Ledger
from predictors.providers import MockProvider, mock_patrick, mock_review, mock_vote
from predictors.round import public_view, run_round
from predictors.schema import PREDICTION_SCHEMA


class FakeClient:
    """Answers like the Messages API, using the mock agent's reasoning as Claude's reply."""

    def __init__(self, stop_reason="end_turn", model="claude-opus-5-5", text=None):
        self.requests, self.stop_reason, self.model, self.text = [], stop_reason, model, text
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.requests.append(kw)
        prompt = kw["messages"][0]["content"]
        if self.text is not None:
            reply = self.text
        elif "Vote for" in prompt:
            reply = json.dumps({"candidate": "Clayton", "reason": "Clearest falsifiable call."})
        elif "Review your own" in prompt:
            reply = json.dumps(mock_review({"agent": "Patrick", "prediction": self.last_prediction,
                                            "outcome": {"direction_correct": True, "return_pct": 3.0}}))
        else:
            self.last_prediction = mock_patrick(public_view(practice_cases()[0]))
            reply = json.dumps(self.last_prediction)
        return NS(model=self.model, stop_reason=self.stop_reason,
                  usage=NS(input_tokens=1000, output_tokens=2000, cache_creation_input_tokens=0,
                           cache_read_input_tokens=0, iterations=None),
                  content=[NS(type="thinking", thinking="Sold-out reports look positive but anecdotal."),
                           NS(type="text", text=reply)])


def provider(client, tmp, **kw):
    cap = SpendCap(run_limit=kw.pop("run_limit", 1.0), total_limit=kw.pop("total_limit", 10.0),
                   log_path=Path(tmp) / "spend.jsonl")
    return ClaudeProvider(client=client, allow_spend=True, cap=cap, **kw)


class ClaudeProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def round_with_patrick_on_claude(self, client, **kw):
        events = []
        claude = provider(client, self.tmp, emit=events.append, **kw)
        agents = default_agents(RoutedProvider({"Patrick": claude}, default=MockProvider()))
        result = run_round(practice_cases()[0], agents, Ledger(), events.append, run_id="T")
        return result, claude, events

    def test_only_patrick_goes_to_claude(self):
        client = FakeClient()
        result, claude, _ = self.round_with_patrick_on_claude(client)
        self.assertEqual([(c["agent"], c["task"]) for c in claude.calls],
                         [("Patrick", "predict"), ("Patrick", "vote"), ("Patrick", "review")])
        self.assertEqual(result["votes"]["Patrick"]["candidate"], "Clayton")

    def test_request_shape(self):
        client = FakeClient()
        self.round_with_patrick_on_claude(client)
        req = client.requests[0]
        self.assertEqual(req["model"], "claude-opus-5-5")
        self.assertEqual(req["thinking"], {"type": "adaptive", "display": "summarized"})
        self.assertEqual(req["output_config"]["effort"], "high")
        self.assertEqual(req["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("minLength", json.dumps(req["output_config"]["format"]["schema"]))
        self.assertEqual(req["fallbacks"], "default")
        self.assertIn("Patrick", req["system"])

    def test_thinking_reaches_patricks_tower_before_his_prediction(self):
        _, _, events = self.round_with_patrick_on_claude(FakeClient())
        patrick = [e for e in events if e.get("agent") == "Patrick"]
        self.assertEqual((patrick[0]["type"], patrick[0]["kind"]), ("note", "thought"))
        self.assertIn("Sold-out reports", patrick[0]["text"])
        self.assertEqual(patrick[1]["type"], "prediction")
        self.assertTrue(patrick[1]["evidence"])

    def test_spend_is_logged_and_priced(self):
        _, claude, _ = self.round_with_patrick_on_claude(FakeClient())
        each = 1000 * 4 / 1e6 + 2000 * 20 / 1e6
        self.assertAlmostEqual(claude.cap.run_spent, 3 * each, places=6)
        self.assertAlmostEqual(claude.cap.total_spent(), 3 * each, places=6)

    def test_fallback_is_priced_at_the_dearer_rate(self):
        self.assertGreater(estimate_cost("claude-opus-5-5", {"output_tokens": 1000, "fell_back": True}),
                           estimate_cost("claude-opus-5-5", {"output_tokens": 1000}))

    def test_no_spend_without_permission(self):
        client = FakeClient()
        claude = ClaudeProvider(client=client, allow_spend=False)
        agents = default_agents(RoutedProvider({"Patrick": claude}, default=MockProvider()))
        with self.assertRaises(SpendCapError):
            run_round(practice_cases()[0], agents, Ledger(), run_id="T")
        self.assertEqual(client.requests, [])

    def test_no_call_without_a_key(self):
        claude = ClaudeProvider(api_key="", allow_spend=True)
        claude.api_key = ""
        with self.assertRaises(ClaudeError):
            claude.generate(NS(system="s", prompt="p", schema={}, agent="Patrick", task="predict", context={}))

    def test_run_limit_stops_before_the_call(self):
        client = FakeClient()
        with self.assertRaises(SpendCapError):
            self.round_with_patrick_on_claude(client, run_limit=0.05)
        self.assertEqual(client.requests, [])

    def test_total_limit_counts_earlier_runs(self):
        (Path(self.tmp) / "spend.jsonl").write_text(json.dumps({"cost_usd": 9.95}) + "\n")
        client = FakeClient()
        with self.assertRaises(SpendCapError):
            self.round_with_patrick_on_claude(client)
        self.assertEqual(client.requests, [])

    def test_refusal_stops_the_round(self):
        with self.assertRaises(ClaudeError):
            self.round_with_patrick_on_claude(FakeClient(stop_reason="refusal"))

    def test_bad_json_is_retried_once_then_fails(self):
        from predictors.agents import AgentError
        client = FakeClient(text="not json")
        with self.assertRaises(AgentError):
            self.round_with_patrick_on_claude(client)
        self.assertEqual(len(client.requests), 2)
        self.assertIn("previous reply was rejected", client.requests[1]["messages"][0]["content"])

    def test_api_schema_keeps_structure(self):
        s = api_schema(PREDICTION_SCHEMA)
        self.assertEqual(s["required"], PREDICTION_SCHEMA["required"])
        self.assertFalse(s["additionalProperties"])
        self.assertEqual(s["properties"]["direction"]["enum"], ["up", "down", "flat"])
        self.assertNotIn("maxItems", s["properties"]["assumptions"])


if __name__ == "__main__":
    unittest.main()
