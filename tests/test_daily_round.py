"""The daily pre-market round with fake market data: decide, stay pending, settle the next morning."""
import contextlib
import io
import json
import math
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
import daily_round  # noqa: E402


def sessions(end, n):
    days, d = [], date.fromisoformat(end)
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d -= timedelta(days=1)
    return days[::-1]


class FakeData:
    """Steady uptrend for UPCO, downtrend for DNCO; SPY flat-ish. Sessions finished up to `last`."""

    def __init__(self, last, next_day=None):
        self.last, self.next_day = last, next_day

    def _series(self, sym, days):
        base = {"UPCO": 50.0, "DNCO": 80.0, "SPY": 600.0}[sym]
        step = {"UPCO": 0.004, "DNCO": -0.004, "SPY": 0.0005}[sym]
        return [(d, round(base * math.exp(step * i + 0.003 * math.sin(i)), 2)) for i, d in enumerate(days)]

    def daily_closes(self, symbols, days=61, now=None):
        ds = sessions(self.last, days)
        return {s: self._series(s, ds) for s in symbols}

    def news(self, symbols, start, end, max_pages=20):
        return [{"headline": "UPCO beats estimates and raises guidance", "symbols": ["UPCO"],
                 "created_at": "2026-12-07T12:00:00Z", "url": "https://example.com/upco", "source": "benzinga"}]

    def sessions_after(self, symbols, after_day, now=None):
        if not self.next_day:
            return {s: [] for s in symbols}
        out = {}
        for s in symbols:
            last = self._series(s, sessions(self.last, 61))[-1][1]
            move = {"UPCO": 1.02, "DNCO": 0.97, "SPY": 1.001}[s]
            out[s] = [(self.next_day, round(last * 1.005, 2), round(last * move, 2))]
        return out


class DailyRoundTest(unittest.TestCase):
    def run_main(self, args, data, now):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = daily_round.main(args, data=data, now=now)
        return code, buf.getvalue()

    def test_decide_then_settle_next_morning(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            # Monday 2026-12-07 at 7:40 AM New York: last finished session is Friday 12-04.
            mon = datetime(2026, 12, 7, 12, 40, tzinfo=timezone.utc)
            code, out = self.run_main(["--state", tmp, "--tickers", "UPCO,DNCO", "--pace", "0"],
                                      FakeData("2026-12-04"), mon)
            self.assertEqual(code, 0, out)
            pending = sorted(state.glob("pending/*.json"))
            self.assertEqual(len(pending), 2, out)
            rec = json.loads(pending[0].read_text())
            self.assertNotIn("outcome", rec["case"])
            self.assertEqual(rec["status"], "pending")
            self.assertIsNotNone(rec["benchmark_close_usd"])
            day = json.loads((state / "days" / "2026-12-07.json").read_text())
            self.assertEqual(len(day["decided"]), 2)

            # Running again the same morning does not decide twice.
            code, out = self.run_main(["--state", tmp, "--tickers", "UPCO,DNCO", "--pace", "0"],
                                      FakeData("2026-12-04"), mon + timedelta(minutes=30))
            self.assertIn("already ran today", out)
            self.assertEqual(len(list(state.glob("pending/*.json"))), 2)

            # Saturday: Monday's session closed; settle only, no new rounds.
            sat = datetime(2026, 12, 12, 12, 10, tzinfo=timezone.utc)
            code, out = self.run_main(["--state", tmp, "--pace", "0"], FakeData("2026-12-04", "2026-12-07"), sat)
            self.assertEqual(code, 0, out)
            self.assertIn("weekend", out)
            self.assertEqual(list(state.glob("pending/*.json")), [])
            settled = sorted(state.glob("settled/2026-12-07/*.json"))
            self.assertEqual(len(settled), 2)
            for f in settled:
                r = json.loads(f.read_text())
                if r["proposal"]:
                    self.assertIn("open_usd", r["outcome"])
                    self.assertIn("proposed_trade_pnl_usd", r["outcome"])
            kinds = [json.loads(line)["kind"] for line in (state / "ledger.jsonl").read_text().splitlines()]
            self.assertIn("pending", kinds)
            self.assertIn("outcome", kinds)
            # The settled rounds carry what the lessons memory needs, and the memory was rebuilt (free).
            r = json.loads(settled[0].read_text())
            self.assertIn("clayton_z", r["learning"])
            self.assertEqual(r["learning"]["modes"]["Patrick"], "mock")
            self.assertTrue((state / "lessons.json").exists())
            day = json.loads((state / "days" / "2026-12-12.json").read_text())
            self.assertIn("lessons", day)
            self.assertEqual(day["lessons"]["changes"], [])  # mock rounds teach nothing

    def test_live_lessons_reach_patricks_prompt(self):
        from predictors import lessons
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from test_lessons import result
            for d in ("2026-12-01", "2026-12-02", "2026-12-03"):
                (state / "settled" / d).mkdir(parents=True)
                (state / "settled" / d / "r.json").write_text(json.dumps(
                    result(d, correct=False, category="already_priced_in", hyp="LESSON-MARKER check the move")))
            prompts = []
            from predictors import providers
            orig = providers.MockProvider.generate

            def spy(self, req):
                prompts.append((req.agent, req.task, req.prompt))
                return orig(self, req)
            providers.MockProvider.generate = spy
            try:
                mon = datetime(2026, 12, 7, 12, 40, tzinfo=timezone.utc)
                code, out = self.run_main(["--state", tmp, "--tickers", "UPCO", "--pace", "0"],
                                          FakeData("2026-12-04"), mon)
            finally:
                providers.MockProvider.generate = orig
            self.assertEqual(code, 0, out)
            argue = [p for a, t, p in prompts if t == "argue"]
            self.assertTrue(argue, out)
            self.assertTrue(any("LESSON-MARKER" in p for a, t, p in prompts if a == "Patrick" and t == "argue"))
            self.assertFalse(any("LESSON-MARKER" in p for a, t, p in prompts if a == "Matthew"))
            for who in ("Patrick", "Matthew"):  # team brief: role, exact output, recipients, history
                self.assertTrue(any("Team brief. You are " + who in p and "Who reads it:" in p
                                    for a, t, p in prompts if a == who and t == "argue"))
            rec = json.loads(sorted(state.glob("pending/*.json"))[0].read_text())
            self.assertEqual(rec["lessons_version"], 1)
            self.assertIn("activated Patrick:review:already_priced_in", out)

    def test_openai_matthew_uses_own_live_lessons_before_rebuttal(self):
        from predictors.providers import MockProvider
        from types import SimpleNamespace
        from test_lessons import result

        calls = []

        class RecordingMatthew(MockProvider):
            cap = SimpleNamespace(run_spent=0, total_spent=lambda: 0)
            completed_calls = 0

            def __init__(self, *args, **kwargs):
                super().__init__()

            def check_access(self):
                pass

            def generate(self, request):
                calls.append(request)
                return super().generate(request)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
                rec = result(day, correct=False, category="already_priced_in", hyp="MATTHEW-MARKER")
                for field in ("arguments", "scores", "reviews"):
                    rec[field]["Matthew"] = rec[field].pop("Patrick")
                rec["learning"]["modes"]["Matthew"] = "openai"
                path = root / "settled" / day / "r.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(rec))
            mon = datetime(2026, 12, 7, 12, 40, tzinfo=timezone.utc)
            with patch.object(daily_round, "OpenAIProvider", RecordingMatthew):
                code, out = self.run_main(["--state", tmp, "--tickers", "UPCO", "--pace", "0",
                                           "--matthew", "openai", "--allow-spend", "--debate-turns", "0"],
                                          FakeData("2026-12-04"), mon)
            self.assertEqual(code, 0, out)
            self.assertEqual([r.task for r in calls], ["argue", "ballot"])
            self.assertIn("MATTHEW-MARKER", calls[0].prompt)
            self.assertNotIn("Patrick's locked argument", calls[0].prompt)
            self.assertIn("Patrick's locked argument", calls[1].prompt)
            pending = json.loads(next(root.glob("pending/*.json")).read_text())
            self.assertEqual(pending["modes"]["Matthew"], "openai")

    def test_openai_matthew_debates_instead_of_separate_rebuttal(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from predictors.providers import MockProvider
        calls = []

        class RecordingMatthew(MockProvider):
            cap = SimpleNamespace(run_spent=0, total_spent=lambda: 0)
            completed_calls = 0

            def __init__(self, *args, **kwargs):
                super().__init__()

            def check_access(self):
                pass

            def generate(self, request):
                calls.append(request)
                return super().generate(request)

        with tempfile.TemporaryDirectory() as tmp:
            mon = datetime(2026, 12, 7, 12, 40, tzinfo=timezone.utc)
            with patch.object(daily_round, "OpenAIProvider", RecordingMatthew):
                code, out = self.run_main(["--state", tmp, "--tickers", "UPCO", "--pace", "0",
                                           "--matthew", "openai", "--allow-spend"], FakeData("2026-12-04"), mon)
            self.assertEqual(code, 0, out)
            kinds = [json.loads(line)["kind"] for line in Path(tmp, "ledger.jsonl").read_text().splitlines()]
            self.assertNotIn("rebuttal", kinds)  # the debate's first turn is Matthew's rebuttal instead
            if "debate" in kinds:
                self.assertEqual([r.task for r in calls].count("ballot"), 1)

    def test_trade_filled_at_open(self):
        from predictors.council import Taylor
        t = Taylor()
        p = {"side": "BUY", "qty": 1.0, "entry_usd": 100.0}
        self.assertEqual(t.pnl({**p, "entry_usd": 102.0}, 103.0), 1.0)

    def test_nothing_pending_waits(self):
        with tempfile.TemporaryDirectory() as tmp:
            tue = datetime(2026, 12, 8, 12, 40, tzinfo=timezone.utc)
            code, out = self.run_main(["--state", tmp, "--tickers", "UPCO", "--pace", "0", "--settle-only"],
                                      FakeData("2026-12-07"), tue)
            self.assertEqual(code, 0, out)
            self.assertIn("nothing pending", out)


if __name__ == "__main__":
    unittest.main()


class BadCloseTest(unittest.TestCase):
    def test_scan_skips_stock_with_zero_close(self):
        from predictors import market_data

        class Data(FakeData):
            def _series(self, sym, days):
                if sym == "ZERO":
                    return [(d, 0.0 if i == 30 else 10.0) for i, d in enumerate(days)]
                return super()._series(sym, days)

            def news(self, *a, **k):
                return []

        old = market_data.universe
        market_data.universe = lambda name: ["UPCO", "ZERO", "DNCO"]
        try:
            msgs = []
            cases = market_data.alpaca_cases(mode="live", data=Data("2026-12-04"), scan="both", top=5, log=msgs.append)
        finally:
            market_data.universe = old
        self.assertNotIn("ZERO", [c["ticker"] for c in cases])
        self.assertTrue(any("ZERO" in m for m in msgs))
