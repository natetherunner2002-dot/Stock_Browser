"""All-day watch with fake market data: free triggers, one paid-style round (mock), the daily cap, the evening settle."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import intraday_watch  # noqa: E402
from predictors import intraday  # noqa: E402
from test_daily_round import FakeData, sessions  # noqa: E402

MON = "2026-12-07"
# Monday 2026-12-07 at 10:30 AM New York (EST, UTC-5).
MON_1030 = datetime(2026, 12, 7, 15, 30, tzinfo=timezone.utc)


class IntradayData(FakeData):
    """Closes finished through Friday; today UPCO is up 6% with big news, DNCO drifts, SPY flat."""

    def __init__(self, today=MON, moves=None, headlines=None, next_day=None):
        super().__init__("2026-12-04", next_day=next_day)
        self.today = today
        self.moves = moves or {"UPCO": 1.06, "DNCO": 0.995, "SPY": 1.001}
        self.headlines = headlines if headlines is not None else [
            {"headline": "UPCO beats estimates and raises guidance", "symbols": ["UPCO"],
             "created_at": "2026-12-07T15:10:00Z", "url": "https://example.com/upco", "source": "benzinga"}]
        self.news_calls = 0

    def snapshots(self, symbols):
        out = {}
        for s in symbols:
            last = self._series(s, sessions(self.last, 61))[-1][1]
            out[s] = {"price_usd": round(last * self.moves.get(s, 1.0), 2), "at": "2026-12-07T15:29:00Z",
                      "prev_close_usd": last, "prev_day": self.last, "open_usd": last, "day": self.today,
                      "volume": 2000, "prev_volume": 1000}
        return out

    def news(self, symbols, start, end, max_pages=20):
        self.news_calls += 1
        return [a for a in self.headlines if set(a["symbols"]) & set(symbols)]

    def sessions_after(self, symbols, after_day, now=None):
        if not self.next_day:
            return {s: [] for s in symbols}
        out = {}
        for s in symbols:
            last = self._series(s, sessions(self.last, 61))[-1][1]
            out[s] = [(self.next_day, round(last * 1.001, 2), round(last * self.moves.get(s, 1.0) * 1.01, 2))]
        return out


def run(args, data, now):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = intraday_watch.main(args, data=data, now=now)
    return code, buf.getvalue()


class TriggerRules(unittest.TestCase):
    def move(self, pct, sd=1.0):
        return {"move_pct": pct, "sd_pct": sd, "sigma": pct / sd, "price_usd": 100 + pct, "prev_close_usd": 100.0}

    def test_big_move_is_a_trigger_small_is_not(self):
        out = intraday.find_triggers({"AAA": self.move(4.0), "BBB": self.move(1.0)})
        self.assertEqual([c["ticker"] for c in out], ["AAA"])
        self.assertEqual(out[0]["kinds"], ["stats"])

    def test_big_move_on_a_wild_stock_is_not(self):
        # 4% is normal for a stock that swings 2% a day
        self.assertEqual(intraday.find_triggers({"AAA": self.move(4.0, sd=2.0)}), [])

    def test_news_needs_the_stock_to_move(self):
        news = intraday.news_hits([{"headline": "AAA wins FDA approval", "symbols": ["AAA"]}], ["AAA", "BBB"])
        self.assertEqual(intraday.find_triggers({"AAA": self.move(0.3)}, news), [])
        out = intraday.find_triggers({"AAA": self.move(1.8), "BBB": self.move(5.0)}, news)
        self.assertEqual(out[0]["ticker"], "BBB")  # 5 swings beats news + 1.8 swings
        self.assertEqual(out[1]["kinds"], ["news"])
        self.assertIn("fda", out[1]["why"])

    def test_news_filters(self):
        arts = [{"headline": "Stocks to watch: AAA, BBB, CCC, DDD beat", "symbols": ["AAA", "BBB", "CCC", "DDD"]},
                {"headline": "AAA shares in focus", "symbols": ["AAA"]},
                {"headline": "Bank of America sector note", "symbols": ["BAC"]},
                {"headline": "BBB CEO steps down", "symbols": ["BBB"]},
                {"headline": "UBS Raises Price Target on AAA to $385", "symbols": ["AAA"]}]
        self.assertEqual(sorted(intraday.news_hits(arts, ["AAA", "BBB", "BAC"])), ["BBB"])
        self.assertEqual(intraday.big_news_words("Goldman downgrades AAA, cuts price target"), ["cuts", "downgrades"])

    def test_market_window(self):
        def at(h, m, day=7):
            return datetime(2026, 12, day, h + 5, m, tzinfo=timezone.utc)  # EST
        self.assertEqual(intraday.market_window(at(9, 40)), "before")
        self.assertEqual(intraday.market_window(at(9, 45)), "scan")
        self.assertEqual(intraday.market_window(at(15, 10)), "late")
        self.assertEqual(intraday.market_window(at(16, 30)), "after")
        self.assertEqual(intraday.market_window(at(11, 0, day=5)), "weekend")

    def test_split_or_stale_data_is_skipped(self):
        bars = [(d, 100.0 + (i % 3)) for i, d in enumerate(sessions("2026-12-04", 30))]
        snap = {"price_usd": 50.0, "prev_close_usd": 202.0, "day": MON, "volume": 1, "prev_volume": 1}
        self.assertIsNone(intraday.move_of(bars, snap, MON))               # 2-for-1 split
        self.assertIsNone(intraday.move_of(bars, {**snap, "prev_close_usd": 101.0, "day": "2026-12-04"}, MON))

    def test_budget(self):
        costs = {"by_day": {"2026-12-07": {"Cameron": 0.2, "Patrick": 0.15}, "2026-12-01": {"Patrick": 1.0},
                            "2026-11-30": {"Patrick": 5.0}}}
        today, month = intraday.costs_today(costs, "2026-12-07")
        self.assertAlmostEqual(today, 0.35)
        self.assertAlmostEqual(month, 1.35)
        b = intraday.DayBudget(1.50, today, 35.0, month)
        self.assertTrue(b.can_start(0.45))
        b.add(0.8)
        self.assertFalse(b.can_start(0.45))
        self.assertTrue(intraday.DayBudget(1.5, 0, 2.0, 1.9).left() < 0.11)  # the month cap binds


class WatchRun(unittest.TestCase):
    def test_wakes_once_on_the_big_mover_then_settles_at_the_decision_price(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            args = ["--state", tmp, "--tickers", "UPCO,DNCO", "--pace", "0"]
            code, out = run(args, IntradayData(), MON_1030)
            self.assertEqual(code, 0, out)
            self.assertIn("UPCO [stats+news]", out)
            pending = sorted(state.glob("pending/*.json"))
            self.assertEqual(len(pending), 1, out)
            rec = json.loads(pending[0].read_text())
            self.assertEqual(rec["case"]["ticker"], "UPCO")
            self.assertEqual(rec["intraday"]["day"], MON)
            self.assertEqual(rec["status"], "pending_simulated")  # not for Taylor's paper pilot by default
            self.assertEqual(rec["case"]["as_of"], "2026-12-04")
            price = rec["intraday"]["price_usd"]
            self.assertAlmostEqual(rec["pub"]["prior_closes_usd"][-1], price, places=2)
            if rec["proposal"]:
                self.assertAlmostEqual(rec["proposal"]["entry_usd"], price, places=2)
            self.assertTrue(any(r["agent"] == "Dillon" for r in rec["case"]["research"]))
            log = json.loads((state / "intraday" / f"{MON}.json").read_text())
            self.assertEqual(log["woken"], ["UPCO"])

            # 15 minutes later: UPCO already had its round, nothing else is moving, nobody is woken.
            code, out = run(args, IntradayData(), datetime(2026, 12, 7, 15, 45, tzinfo=timezone.utc))
            self.assertEqual(code, 0, out)
            self.assertIn("Nothing new worth waking", out)
            self.assertEqual(len(list(state.glob("pending/*.json"))), 1)

            # 6:15 PM: scored on today's close, filled at the decision price (not the open).
            code, out = run(args, IntradayData(next_day=MON), datetime(2026, 12, 7, 23, 15, tzinfo=timezone.utc))
            self.assertEqual(code, 0, out)
            self.assertEqual(list(state.glob("pending/*.json")), [])
            done = json.loads(next(state.glob(f"settled/{MON}/*.json")).read_text())
            self.assertNotIn("open_usd", done["outcome"])
            self.assertAlmostEqual(done["outcome"]["entry_usd"], price, places=2)

    def test_reviews_are_free_when_switched_off(self):
        import os
        from unittest.mock import patch
        import daily_round
        from predictors.claude_provider import ClaudeProvider

        def paid(self, req):
            raise AssertionError("a paid review was asked for")
        for morning in (False, True):
            with self.subTest(morning=morning), tempfile.TemporaryDirectory() as tmp, \
                    patch.dict(os.environ, {"PATRICK_REVIEWS": "off"}), patch.object(ClaudeProvider, "generate", paid):
                state = Path(tmp)
                run(["--state", tmp, "--tickers", "UPCO,DNCO", "--pace", "0"], IntradayData(), MON_1030)
                f = next(state.glob("pending/*.json"))
                rec = json.loads(f.read_text())
                rec["modes"] = {**(rec.get("modes") or {}), "Patrick": "claude"}   # decided on Claude: paid by default
                f.write_text(json.dumps(rec))
                args = ["--state", tmp, "--patrick", "claude", "--allow-spend", "--pace", "0"]
                evening = datetime(2026, 12, 7, 23, 15, tzinfo=timezone.utc)
                if morning:
                    with contextlib.redirect_stdout(io.StringIO()) as buf:
                        code = daily_round.main(args + ["--settle-only"], data=IntradayData(next_day=MON), now=evening)
                    out = buf.getvalue()
                else:
                    code, out = run(args, IntradayData(next_day=MON), evening)
                self.assertEqual(code, 0, out)
                self.assertEqual(list(state.glob("pending/*.json")), [], out)
                done = json.loads(next(state.glob(f"settled/{MON}/*.json")).read_text())
                self.assertIn("Patrick", done["reviews"])

    def test_dry_run_saves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = run(["--state", tmp, "--tickers", "UPCO,DNCO", "--dry-run", "--pace", "0"],
                            IntradayData(), MON_1030)
            self.assertEqual(code, 0, out)
            self.assertIn("Dry run: would wake UPCO", out)
            self.assertEqual(list(Path(tmp).glob("pending/*.json")), [])
            self.assertFalse((Path(tmp) / "intraday").exists())

    def test_daily_cap_stops_paid_round_before_any_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "costs.json").write_text(json.dumps({"by_day": {MON: {"Cameron": 0.6, "Patrick": 0.6}}}))
            code, out = run(["--state", tmp, "--tickers", "UPCO,DNCO", "--pace", "0", "--cameron", "grok",
                             "--patrick", "claude", "--allow-spend"], IntradayData(), MON_1030)
            self.assertIn("not started, daily cap", out)
            self.assertEqual(list(Path(tmp).glob("pending/*.json")), [])
            self.assertFalse((Path(tmp) / "intraday_claude_spend.jsonl").exists())

    def test_morning_pick_is_not_run_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pending").mkdir()
            (Path(tmp) / "pending" / "UPCO-2026-12-04-x.json").write_text(json.dumps(
                {"case": {"ticker": "UPCO"}, "decided_at": "2026-12-07T12:10:00+00:00", "trade": None}))
            code, out = run(["--state", tmp, "--tickers", "UPCO,DNCO", "--pace", "0"], IntradayData(), MON_1030)
            self.assertIn("Nothing new worth waking", out)

    def test_quiet_outside_hours_and_holidays(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = run(["--state", tmp, "--tickers", "UPCO"], IntradayData(),
                            datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc))  # 9:00 AM
            self.assertIn("Outside market hours", out)
            code, out = run(["--state", tmp, "--tickers", "UPCO,DNCO", "--pace", "0"],
                            IntradayData(today="2026-12-04"), MON_1030)  # no trades today
            self.assertIn("Market closed today", out)


if __name__ == "__main__":
    unittest.main()
