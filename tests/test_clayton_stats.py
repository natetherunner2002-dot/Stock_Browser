"""Clayton's statistics forecaster and the optional explainer. No network, no spending."""
import json
import math
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from predictors import clayton_stats as cs  # noqa: E402
from predictors.agents import PredictionAgent, default_agents  # noqa: E402
from predictors.cases import practice_cases  # noqa: E402
from predictors.claude_provider import RoutedProvider, SpendCap  # noqa: E402
from predictors.ledger import Ledger  # noqa: E402
from predictors.providers import MockProvider  # noqa: E402
from predictors.round import public_view, run_round  # noqa: E402
from predictors.schema import PREDICTION_SCHEMA, REVIEW_SCHEMA, VOTE_SCHEMA, validate  # noqa: E402


def walk(n, drift, vol, seed=1, start=100.0):
    rng = random.Random(seed)
    closes = [start]
    for _ in range(n - 1):
        closes.append(closes[-1] * math.exp(rng.gauss(drift, vol) / 100))
    return closes


def case_with(closes, ticker="TST"):
    return {"case_id": ticker, "ticker": ticker, "horizon": "next session close", "benchmark": "S&P 500",
            "benchmark_expected_return_pct": 0.05, "prior_closes_usd": closes[-3:], "price_history_usd": closes,
            "research": [], "outcome": {"close_usd": closes[-1] * 1.01, "benchmark_return_pct": 0.1}}


def stats_round(case, explainer=None):
    events = []
    stats = cs.ClaytonStatsProvider(emit=events.append, explainer=explainer)
    provider = RoutedProvider({"Clayton": stats}, default=MockProvider())
    result = run_round(case, default_agents(provider), Ledger(), events.append, run_id="t")
    return result, events, stats


class StatisticsTests(unittest.TestCase):
    def test_returns_and_trend(self):
        closes = [100 * 1.01 ** i for i in range(30)]
        r = cs.daily_returns(closes)
        self.assertTrue(all(abs(x - math.log(1.01) * 100) < 1e-9 for x in r))
        slope, t = cs.trend(closes)
        self.assertAlmostEqual(slope, math.log(1.01) * 100, places=6)

    def test_too_little_history_means_no_change_and_abstain(self):
        st = cs.analyze([100, 101, 102])
        self.assertEqual(st["expected_return_pct"], 0)
        self.assertFalse(st["call"])
        p = cs.prediction_from(st, case_with([100, 101, 102]))
        self.assertEqual((p["direction"], p["action"]), ("flat", "abstain"))
        validate(p, PREDICTION_SCHEMA)

    def test_less_than_a_year_never_calls(self):
        for seed in range(10):
            st = cs.analyze(walk(200, 0.6, 0.5, seed=seed))
            self.assertFalse(st["call"])
            self.assertEqual(cs.prediction_from(st, case_with(walk(200, 0.6, 0.5, seed=seed)))["action"], "abstain")

    def test_pure_noise_rarely_calls(self):
        calls = sum(cs.analyze(walk(300, 0.0, 1.5, seed=s))["call"] for s in range(40))
        self.assertLessEqual(calls, 10)

    def test_strong_year_after_a_dip_is_a_buy_call(self):
        closes = walk(280, 0.25, 1.0, seed=3)
        closes += [closes[-1] * f for f in (0.99, 0.98, 0.975, 0.97, 0.965)]
        st = cs.analyze(closes)
        self.assertGreater(st["expected_return_pct"], 0)
        self.assertTrue(st["call"], st)
        p = cs.prediction_from(st, case_with(closes))
        self.assertEqual((p["direction"], p["action"]), ("up", "buy"))
        self.assertLess(p["probability"], 0.7)
        self.assertEqual(p["forecast_usd"], round(closes[-1], 2))  # target stays at the last close; the lean drives the call
        validate(p, PREDICTION_SCHEMA)

    def test_ranges_hold_the_target(self):
        st = cs.analyze(walk(300, 0.0, 1.5, seed=5))
        lo50, hi50 = st["range50_usd"]
        lo80, hi80 = st["range80_usd"]
        target = round(st["last_usd"] * (1 + st["expected_return_pct"] / 100), 2)
        self.assertTrue(lo80 < lo50 <= target <= hi50 < hi80)

    def test_contributions_add_up_to_the_forecast(self):
        f = cs.model_features(walk(300, 0.1, 1.2, seed=7), walk(10, 0.0, 1.0, seed=8))
        self.assertAlmostEqual(sum(cs.model_contributions(f).values()), cs.model_forecast(f), places=9)

    def test_probabilities_are_a_distribution(self):
        for mu in (-1.0, 0.0, 0.3, 2.0):
            ps = cs.band_probabilities(mu, 1.5)
            self.assertAlmostEqual(sum(ps.values()), 1.0, places=9)

    def test_features_use_only_past_prices(self):
        closes = walk(300, 0.1, 1.0)
        changed = closes[:-1] + [closes[-1] * 1.5]  # a different final day must not change the day before
        self.assertEqual(cs.model_features(closes[:-1]), cs.model_features(changed[:-1]))

    def test_model_file_is_the_tuned_one(self):
        m = cs.MODEL
        self.assertEqual(m["version"], 2)
        self.assertEqual(sorted(m["weights"]), sorted(["intercept"] + m["features"]))
        self.assertLess(m["fitted"][:10], m["holdout"]["from"])   # fitted only on days before the holdout


class ClaytonInRoundTests(unittest.TestCase):
    def test_full_rounds_validate_and_notes_come_first(self):
        for case in practice_cases():
            result, events, stats = stats_round(case)
            p = result["predictions"]["Clayton"]
            validate({k: v for k, v in p.items() if k != "made_at"}, PREDICTION_SCHEMA)
            self.assertNotEqual(result["votes"]["Clayton"]["candidate"], "Clayton")
            validate(result["votes"]["Clayton"], VOTE_SCHEMA)
            validate(result["reviews"]["Clayton"], REVIEW_SCHEMA)
            kinds = [(e.get("type"), e.get("agent")) for e in events]
            note = kinds.index(("note", "Clayton"))
            self.assertLess(note, kinds.index(("prediction", "Clayton")))
            self.assertEqual(stats.calls, [("Clayton", "predict"), ("Clayton", "vote"), ("Clayton", "review")])

    def test_never_sees_the_outcome(self):
        case = practice_cases()[0]
        seen = []

        class Spy(cs.ClaytonStatsProvider):
            def generate(self, request):
                seen.append(json.dumps(request.context))
                return super().generate(request)

        provider = RoutedProvider({"Clayton": Spy()}, default=MockProvider())
        run_round(case, default_agents(provider), Ledger(), run_id="t")
        self.assertNotIn("close_usd", seen[0])
        self.assertNotIn("outcome", seen[0])

    def test_forecast_function(self):
        for case in practice_cases():
            validate(cs.forecast(public_view(case)), PREDICTION_SCHEMA)
        short = {k: v for k, v in public_view(practice_cases()[0]).items() if k != "price_history_usd"}
        self.assertEqual(cs.forecast(short)["action"], "abstain")

    def test_validation_still_applies(self):
        agent = PredictionAgent("Clayton", cs.ClaytonStatsProvider())
        p = agent.predict(public_view(case_with(walk(80, 0.3, 1.0))))
        self.assertEqual(agent.rejections, [])
        self.assertEqual(p["ticker"], "TST")

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_events_accepted_by_server(self):
        events = []
        for case in practice_cases():
            events += stats_round(case)[1]
        script = ("const {normalizeEvent}=require(process.argv[1]);"
                  "const evs=JSON.parse(require('fs').readFileSync(0,'utf8'));"
                  "console.log(JSON.stringify(evs.map(normalizeEvent).filter(r=>r.error)));")
        out = subprocess.run(["node", "-e", script, str(ROOT / "server" / "events.js")],
                             input=json.dumps(events), capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout), [])


class FakeHaiku:
    def __init__(self, text="Prices barely moved, so Clayton expects no change.", stop_reason="end_turn"):
        self.requests, self.text, self.stop_reason = [], text, stop_reason
        self.messages = NS(create=self.create)

    def create(self, **kw):
        self.requests.append(kw)
        return NS(content=[NS(type="thinking", thinking=""), NS(type="text", text=self.text)],
                  stop_reason=self.stop_reason, model=kw["model"],
                  usage=NS(input_tokens=900, output_tokens=120, cache_creation_input_tokens=0,
                           cache_read_input_tokens=0))


class ExplainerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cap = SpendCap(run_limit=0.05, total_limit=1, log_path=Path(self.tmp.name) / "spend.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_off_by_default(self):
        client = FakeHaiku()
        ex = cs.ClaudeExplainer(self.cap, api_key="k", client=client)
        _, events, _ = stats_round(practice_cases()[0], explainer=ex)
        self.assertEqual(client.requests, [])
        self.assertFalse(any("In plain words" in e.get("text", "") for e in events))

    def test_adds_a_note_and_logs_spend(self):
        client = FakeHaiku()
        ex = cs.ClaudeExplainer(self.cap, api_key="k", client=client, allow_spend=True)
        _, events, _ = stats_round(practice_cases()[0], explainer=ex)
        self.assertEqual(len(client.requests), 1)
        req = client.requests[0]
        self.assertEqual(req["model"], "claude-haiku-5-5")
        self.assertEqual(req["output_config"], {"effort": "low"})
        notes = [e["text"] for e in events if e.get("type") == "note" and e["agent"] == "Clayton"]
        self.assertTrue(any(n.startswith("In plain words: Prices barely moved") for n in notes))
        self.assertAlmostEqual(ex.calls[0]["cost_usd"], (900 * 0.10 + 120 * 0.50) / 1e6, places=9)
        self.assertGreater(self.cap.total_spent(), 0)

    def test_cap_and_failures_skip_without_stopping_the_round(self):
        tiny = SpendCap(run_limit=0.0, total_limit=1, log_path=None)
        ex = cs.ClaudeExplainer(tiny, api_key="k", client=FakeHaiku(), allow_spend=True)
        result, _, _ = stats_round(practice_cases()[0], explainer=ex)
        self.assertIn("Clayton", result["reviews"])
        self.assertTrue(ex.errors)

        refused = cs.ClaudeExplainer(self.cap, api_key="k", client=FakeHaiku(stop_reason="refusal"),
                                     allow_spend=True)
        _, events, _ = stats_round(practice_cases()[0], explainer=refused)
        self.assertFalse(any("In plain words" in e.get("text", "") for e in events))


if __name__ == "__main__":
    unittest.main()
