"""Tests for the prediction agents. Standard library only, no model calls:
    python3 -m unittest discover -s tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from predictors import providers  # noqa: E402
from predictors.agents import AgentError, PredictionAgent, default_agents  # noqa: E402
from predictors.cases import practice_cases  # noqa: E402
from predictors.ledger import Ledger, LedgerError  # noqa: E402
from predictors.providers import MockProvider, ModelRequest, OllamaProvider  # noqa: E402
from predictors.round import public_view, run_round  # noqa: E402
from predictors.schema import PREDICTION_SCHEMA, SchemaError, validate  # noqa: E402

SECRET_CLOSE = 123.4567  # an outcome value that must never reach an agent before the trade


def acme(**outcome):
    case = practice_cases()[0]
    case["outcome"] = {**case["outcome"], **outcome}
    return case


def run(case=None, provider=None, **kw):
    provider = provider or MockProvider()
    ledger, events = Ledger(), []
    result = run_round(case or acme(), default_agents(provider), ledger, events.append, run_id="t", **kw)
    return result, ledger, events, provider


class RoundTests(unittest.TestCase):
    def test_full_round_records_everything_and_verifies(self):
        result, ledger, events, _ = run()
        kinds = [r["kind"] for r in ledger.records()]
        self.assertEqual(kinds.count("prediction"), 3)
        self.assertEqual(kinds.count("vote"), 3)
        self.assertEqual(kinds.count("review"), 3)
        self.assertEqual(kinds.count("outcome"), 1)
        self.assertTrue(ledger.verify())
        for p in result["predictions"].values():
            validate({k: v for k, v in p.items() if k != "made_at"}, PREDICTION_SCHEMA)
        self.assertEqual(result["trade"]["side"], "BUY")
        self.assertEqual(result["outcome"]["taylor_pnl_usd"], 3.0)  # Drew's ACME result: +$3

    def test_predictions_locked_before_any_vote_and_outcome_after_trade(self):
        _, ledger, _, _ = run()
        seq = {k: [r["seq"] for r in ledger.records(k)] for k in ("prediction", "vote", "trade", "outcome", "review")}
        self.assertLess(max(seq["prediction"]), min(seq["vote"]))
        self.assertLess(max(seq["vote"]), seq["trade"][0])
        self.assertLess(seq["trade"][0], seq["outcome"][0])
        self.assertLess(seq["outcome"][0], min(seq["review"]))

    def test_outcome_hidden_until_review(self):
        _, _, _, provider = run(acme(close_usd=SECRET_CLOSE))
        for req in provider.calls:
            seen = req.prompt + json.dumps(req.context)
            if req.task in ("predict", "vote"):
                self.assertNotIn(str(SECRET_CLOSE), seen, f"{req.agent} saw the outcome during {req.task}")
            else:
                self.assertIn(str(SECRET_CLOSE), seen)

    def test_predictions_are_independent(self):
        case = acme()
        _, _, _, provider = run(case)
        for req in [r for r in provider.calls if r.task == "predict"]:
            self.assertEqual(req.context, public_view(case))
            for other in ("Patrick", "Matthew", "Clayton"):
                if other != req.agent:
                    self.assertNotIn(f"You are {other}", req.prompt)

    def test_votes_never_for_self_and_see_locked_predictions(self):
        result, ledger, _, provider = run()
        locked = {r["agent"]: r["data"] for r in ledger.records("prediction")}
        for req in [r for r in provider.calls if r.task == "vote"]:
            self.assertNotIn(req.agent, req.context["candidates"])
            for a, p in req.context["candidates"].items():
                self.assertEqual(p, locked[a])
        for a, v in result["votes"].items():
            self.assertNotEqual(a, v["candidate"])

    def test_tie_goes_to_taylor(self):
        cycle = {"Patrick": "Matthew", "Matthew": "Clayton", "Clayton": "Patrick"}
        overrides = {(a, "vote"): (lambda ctx, c=c: {"candidate": c, "reason": "test"}) for a, c in cycle.items()}
        result, _, events, _ = run(provider=MockProvider(overrides))
        self.assertTrue(result["tiebreak"])
        self.assertEqual(result["tally"]["status"], "decision_required")
        opened = [e for e in events if e.get("status") == "open"][0]
        self.assertTrue(opened["tiebreak"])
        self.assertIn(result["winner"], ("Patrick", "Clayton"))  # Matthew abstains on ACME

    def test_abstaining_winner_means_no_trade(self):
        def flat(ctx):
            p = providers.mock_clayton({**ctx, "prior_closes_usd": [100, 100, 100]})
            return p
        overrides = {(a, "predict"): flat for a in ("Patrick", "Matthew", "Clayton")}
        result, ledger, events, _ = run(provider=MockProvider(overrides))
        self.assertIsNone(result["trade"])
        self.assertFalse([e for e in events if e.get("agent") == "Taylor"])
        self.assertEqual(ledger.records("trade")[0]["data"]["skipped"], "winning call abstained")

    def test_short_trade_loses_when_price_rises(self):
        result, _, events, _ = run(practice_cases()[2])  # ORIN: Matthew's sell call wins, price rises
        self.assertEqual(result["trade"]["side"], "SELL")
        self.assertLess(result["outcome"]["taylor_pnl_usd"], 0)
        self.assertEqual(events[-1]["status"], "closed")

    def test_event_order_for_the_towers(self):
        _, _, events, _ = run()
        types = [e.get("type", "trade") for e in events]
        self.assertEqual(types[:2], ["research", "research"])
        self.assertEqual(types[2:8], ["prediction"] * 6)  # 3 calls, then 3 votes (same ids)
        self.assertEqual([e.get("status") for e in events[8:] if e.get("type") != "note"], ["open", "closed"])
        self.assertEqual([e["agent"] for e in events if e.get("type") == "note"], ["Patrick", "Matthew", "Clayton"])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TowersFormatTests(unittest.TestCase):
    def test_every_event_is_accepted_by_the_server_normalizer(self):
        events = []
        for case in practice_cases():
            run_round(case, default_agents(MockProvider()), Ledger(), events.append, run_id=case["case_id"])
        script = ("const {normalizeEvent}=require(process.argv[1]);"
                  "const evs=JSON.parse(require('fs').readFileSync(0,'utf8'));"
                  "const bad=evs.map(normalizeEvent).filter(r=>r.error);"
                  "console.log(JSON.stringify(bad));")
        out = subprocess.run(["node", "-e", script, str(ROOT / "server" / "events.js")],
                             input=json.dumps(events), capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout), [])


class AgentValidationTests(unittest.TestCase):
    def ctx(self):
        return public_view(acme())

    def test_retry_after_bad_json_then_success(self):
        replies = iter(["not json at all", None])

        def flaky(ctx):
            r = next(replies)
            return r if r is not None else providers.mock_patrick(ctx)
        agent = PredictionAgent("Patrick", MockProvider({("Patrick", "predict"): flaky}))
        self.assertEqual(agent.predict(self.ctx())["ticker"], "ACME")
        self.assertIn("previous reply was rejected", agent.provider.calls[1].prompt)

    def test_gives_up_after_retries(self):
        bad = MockProvider({("Patrick", "predict"): lambda ctx: {"ticker": "ACME"}})
        with self.assertRaises(AgentError):
            PredictionAgent("Patrick", bad).predict(self.ctx())
        self.assertEqual(len(bad.calls), 2)

    def test_rejects_inconsistent_prediction(self):
        def wrong_sign(ctx):
            p = providers.mock_patrick(ctx)
            p["direction"] = "down"
            return p
        with self.assertRaisesRegex(AgentError, "disagree"):
            PredictionAgent("Patrick", MockProvider({("Patrick", "predict"): wrong_sign})).predict(self.ctx())

    def test_rejects_wrong_ticker(self):
        def other(ctx):
            return {**providers.mock_patrick(ctx), "ticker": "ZZZ"}
        with self.assertRaisesRegex(AgentError, "ticker"):
            PredictionAgent("Patrick", MockProvider({("Patrick", "predict"): other})).predict(self.ctx())

    def test_self_vote_is_rejected(self):
        agent = PredictionAgent("Patrick", MockProvider({("Patrick", "vote"):
                                                         lambda ctx: {"candidate": "Patrick", "reason": "me"}}))
        p = providers.mock_patrick(self.ctx())
        with self.assertRaisesRegex(AgentError, "candidate"):
            agent.vote(p, {"Matthew": p, "Clayton": p})

    def test_accepts_fenced_json(self):
        fenced = lambda ctx: "Here you go:\n```json\n" + json.dumps(providers.mock_clayton(ctx)) + "\n```"  # noqa: E731
        agent = PredictionAgent("Clayton", MockProvider({("Clayton", "predict"): fenced}))
        self.assertEqual(agent.predict(self.ctx())["direction"], "up")


class SchemaTests(unittest.TestCase):
    def good(self):
        return providers.mock_patrick(public_view(acme()))

    def test_valid(self):
        validate(self.good(), PREDICTION_SCHEMA)

    def test_errors(self):
        cases = {
            "missing": lambda p: p.pop("assumptions"),
            "enum": lambda p: p.update(direction="sideways"),
            "range": lambda p: p.update(probability=1.4),
            "type": lambda p: p.update(forecast_usd="103"),
            "bool-not-number": lambda p: p.update(probability=True),
            "extra": lambda p: p.update(secret="x"),
            "empty-list": lambda p: p.update(supporting_evidence=[]),
            "blank": lambda p: p.update(summary="   "),
        }
        for name, change in cases.items():
            p = self.good()
            change(p)
            with self.subTest(name), self.assertRaises(SchemaError):
                validate(p, PREDICTION_SCHEMA)


class LedgerTests(unittest.TestCase):
    def test_file_roundtrip_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ledger.jsonl")
            led = Ledger(path)
            led.append("prediction", "r1", {"forecast_usd": 104}, agent="Patrick")
            led.append("prediction", "r1", {"forecast_usd": 99}, agent="Matthew")
            self.assertEqual(len(Ledger(path).records()), 2)
            lines = Path(path).read_text().splitlines()
            lines[0] = lines[0].replace("104", "103")
            Path(path).write_text("\n".join(lines) + "\n")
            with self.assertRaises(LedgerError):
                Ledger(path)

    def test_returned_records_are_copies(self):
        led = Ledger()
        led.append("prediction", "r1", {"x": [1]})
        led.records()[0]["data"]["x"].append(2)
        self.assertTrue(led.verify())
        self.assertEqual(led.records()[0]["data"]["x"], [1])


class OllamaProviderTests(unittest.TestCase):
    def test_request_shape(self):
        sent = {}

        class Res:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"message": {"content": '{"candidate": "Matthew", "reason": "x"}'}}).encode()

        def fake_urlopen(req, timeout):
            sent["url"], sent["body"] = req.full_url, json.loads(req.data)
            return Res()

        req = ModelRequest("Patrick", "vote", "sys", "prompt", {"type": "object"})
        with mock.patch("urllib.request.urlopen", fake_urlopen):
            out = OllamaProvider(model="qwen2.5:7b-instruct", host="127.0.0.1:11434").generate(req)
        self.assertEqual(sent["url"], "http://127.0.0.1:11434/api/chat")
        self.assertEqual(sent["body"]["format"], {"type": "object"})
        self.assertFalse(sent["body"]["stream"])
        self.assertEqual(json.loads(out)["candidate"], "Matthew")

    def test_no_paid_providers(self):
        with self.assertRaises(ValueError):
            providers.get_provider("anthropic")


if __name__ == "__main__":
    unittest.main()
