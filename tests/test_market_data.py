"""Tests for the Alpaca market-data source, with a fake HTTP opener (no network, no keys)."""
import io
import json
import math
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "examples"))

from predictors import market_data  # noqa: E402
from predictors.clayton_stats import forecast  # noqa: E402
from predictors.market_data import AlpacaData, MarketDataError, alpaca_cases, keys_from_env, replay_case  # noqa: E402

NOW = datetime(2026, 12, 4, 23, 0, tzinfo=timezone.utc)  # Friday 6 PM New York, market closed


def weekdays(n, end=date(2026, 12, 4)):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return list(reversed(out))


def fake_bars(symbol, n=70):
    base = {"SPY": 600.0, "AAPL": 200.0}.get(symbol, 100.0)
    return [{"t": f"{d}T05:00:00Z", "o": 1, "h": 1, "l": 1, "v": 1,
             "c": round(base * math.exp(0.002 * i + 0.01 * math.sin(i)), 2)} for i, d in enumerate(weekdays(n))]


class FakeOpener:
    """Serves bars in two pages so pagination is exercised."""

    def __init__(self, status=200):
        self.requests, self.status = [], status

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        if self.status != 200:
            raise urllib.error.HTTPError(req.full_url, self.status, "err", {}, io.BytesIO(b'{"message":"forbidden"}'))
        q = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
        syms = q["symbols"][0].split(",")
        if "/news" in req.full_url:
            self.news_params = q
            return io.BytesIO(json.dumps({"news": [
                {"id": 1, "headline": "AAPL beat estimates with record growth", "summary": "", "source": "benzinga",
                 "created_at": "2026-12-03T15:00:00Z", "url": "https://example.com/a", "symbols": ["AAPL"]},
                {"id": 2, "headline": "AAPL partnership approved", "summary": "Regulators approved it.",
                 "source": "benzinga", "created_at": "2026-12-03T14:00:00Z", "url": "https://example.com/b",
                 "symbols": ["AAPL"]},
                {"id": 3, "headline": "Market wrap", "summary": "", "source": "benzinga",
                 "created_at": "2026-12-03T13:00:00Z", "url": "https://example.com/c",
                 "symbols": ["AAPL", "MSFT", "NVDA", "AMZN"]}], "next_page_token": None}).encode())
        if "page_token" not in q:
            body = {"bars": {s: fake_bars(s)[:40] for s in syms}, "next_page_token": "p2"}
        else:
            body = {"bars": {s: fake_bars(s)[40:] for s in syms}, "next_page_token": None}
        return io.BytesIO(json.dumps(body).encode())


class MarketDataTests(unittest.TestCase):
    def data(self, **kw):
        return AlpacaData("kid", "sec", opener=FakeOpener(**kw))

    def test_keys_from_env_accepts_all_names(self):
        self.assertEqual(keys_from_env({"ALPACA_API_KEY_ID": "a", "ALPACA_API_SECRET_KEY": "b"}), ("a", "b"))
        self.assertEqual(keys_from_env({"APCA_API_KEY_ID": "a", "APCA_API_SECRET_KEY": "b"}), ("a", "b"))
        self.assertEqual(keys_from_env({"ALPACA_API_KEY": "a", "ALPACA_SECRET_KEY": "b"}), ("a", "b"))
        self.assertEqual(keys_from_env({}), (None, None))

    def test_headers_pages_and_trim(self):
        d = self.data()
        bars = d.daily_closes(["AAPL", "SPY"], days=61, now=NOW)
        self.assertEqual(len(d.opener.requests), 2)
        r = d.opener.requests[0]
        self.assertEqual(r.get_header("Apca-api-key-id"), "kid")
        self.assertIn("feed=iex", r.full_url)
        self.assertIn("timeframe=1Day", r.full_url)
        self.assertEqual(len(bars["AAPL"]), 61)
        self.assertEqual(bars["AAPL"][-1][0], "2026-12-04")

    def test_drops_todays_unfinished_bar(self):
        midday = datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc)  # noon New York
        bars = self.data().daily_closes(["AAPL"], now=midday)
        self.assertEqual(bars["AAPL"][-1][0], "2026-12-03")

    def test_http_error_has_hint(self):
        with self.assertRaisesRegex(MarketDataError, "403.*feed"):
            self.data(status=403).daily_closes(["AAPL"], now=NOW)

    def test_replay_case_hides_last_close_in_outcome(self):
        bars = [(d, float(i + 100)) for i, d in enumerate(weekdays(61))]
        spy = [(d, 500.0 + i) for i, d in enumerate(weekdays(61))]
        c = replay_case("AAPL", bars, spy)
        self.assertEqual(len(c["price_history_usd"]), 60)
        self.assertEqual(c["price_history_usd"][-1], 159.0)
        self.assertEqual(c["prior_closes_usd"], [157.0, 158.0, 159.0])
        self.assertEqual(c["outcome"]["close_usd"], 160.0)
        self.assertNotIn(160.0, c["price_history_usd"])
        self.assertEqual(c["outcome"]["date"], "2026-12-04")
        self.assertAlmostEqual(c["outcome"]["benchmark_return_pct"], round((560 / 559 - 1) * 100, 3))
        self.assertEqual(c["case_id"], "AAPL-2026-12-03")
        # Clayton's SPY closes stop at the decision day too: the outcome day's 560 must not be there
        self.assertEqual(c["benchmark_history_usd"], [554.0, 555.0, 556.0, 557.0, 558.0, 559.0])

    def test_replay_case_keeps_a_year_for_clayton(self):
        bars = [(d, 100.0 + i * 0.1) for i, d in enumerate(weekdays(300))]
        c = replay_case("AAPL", bars, bars)
        self.assertEqual(len(c["price_history_usd"]), 260)
        self.assertEqual(c["prior_closes_usd"], c["price_history_usd"][-3:])

    def test_short_history_refused(self):
        with self.assertRaises(MarketDataError):
            replay_case("X", [("2026-12-01", 1.0)] * 5)

    def test_missing_ticker_refused(self):
        with self.assertRaisesRegex(MarketDataError, "ZZZZ"):
            class Empty:
                def daily_closes(self, symbols):
                    return {"SPY": [("2026-12-04", 1.0)]}
            alpaca_cases(["ZZZZ"], data=Empty())

    def test_clayton_runs_on_real_shaped_case(self):
        d = self.data()
        d.daily_closes = lambda syms, f=d.daily_closes: f(syms, now=NOW)
        for mode in ("replay", "live"):
            (c,) = alpaca_cases(["AAPL"], mode=mode, data=d)
            p = forecast({k: v for k, v in c.items() if k != "outcome"})
            self.assertEqual(p["ticker"], "AAPL")
            self.assertEqual(("outcome" in c), mode == "replay")

    def bound(self):
        d = self.data()
        d.daily_closes = lambda syms, f=d.daily_closes: f(syms, now=NOW)
        return d

    def test_dillon_news_before_the_decision_only(self):
        d = self.bound()
        (c,) = alpaca_cases(["AAPL"], data=d, news=True)
        q = d.opener.news_params
        self.assertEqual(q["start"][0], "2026-12-02T21:00:00Z")  # Dec 2 close, 4 PM New York
        self.assertEqual(q["end"][0], "2026-12-03T21:00:00Z")    # decision: Dec 3 close
        self.assertEqual([r["agent"] for r in c["research"]], ["Dillon", "Dillon"])  # market wrap skipped
        self.assertEqual(c["research"][0]["links"], ["https://example.com/a"])
        self.assertIn("Regulators approved it.", c["research"][1]["finding"])
        self.assertNotIn("_news_window", c)

    def test_scan_skips_a_stock_with_a_bad_close(self):
        d = self.bound()
        def closes(syms, f=d.daily_closes):
            bars = f(syms)
            bad = sorted(s for s in bars if s != "SPY")[0]
            bars[bad] = bars[bad][:-3] + [(bars[bad][-3][0], 0.0)] + bars[bad][-2:]
            return bars
        d.daily_closes = closes
        logs = []
        cases = alpaca_cases(data=d, scan="nasdaq100", top=3, log=logs.append)
        self.assertEqual(len(cases), 3)
        self.assertTrue(any("bad close" in line for line in logs))

    def test_scan_keeps_top_from_both_indexes(self):
        from predictors.market_data import universe
        both = universe("both")
        self.assertGreater(len(both), 480)
        self.assertEqual(len(both), len(set(both)))
        self.assertIn("BRK.B", both)
        cases = alpaca_cases(data=self.bound(), scan="nasdaq100", top=3, news=True)
        self.assertEqual(len(cases), 3)
        self.assertEqual(cases[0]["ticker"], "AAPL")  # the only one with news in the fake feed

    def test_rounds_run_on_alpaca_cases(self):
        import council_round
        import prediction_round
        d = self.data()
        orig = market_data.AlpacaData
        market_data.AlpacaData = lambda feed="iex": self.bound()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                for mod in (prediction_round, council_round):
                    rc = mod.main(["--source", "alpaca", "--tickers", "AAPL,MSFT", "--ledger", f"{tmp}/{mod.__name__}.jsonl"])
                    self.assertEqual(rc, 0, mod.__name__)
                    rc = mod.main(["--source", "alpaca", "--scan", "both", "--top", "2", "--news",
                                   "--ledger", f"{tmp}/{mod.__name__}-scan.jsonl"])
                    self.assertEqual(rc, 0, mod.__name__)
        finally:
            market_data.AlpacaData = orig


if __name__ == "__main__":
    unittest.main()


class SetupScanTests(unittest.TestCase):
    def test_setups_are_attached_and_ranked_first(self):
        from predictors.market_data import attach_setups
        quiet = [(f"2026-01-{i:03d}", 100.0, 101.0, 99.0, 100.0 + (i % 5) * 0.1, 300_000.0) for i in range(259)]
        gap = quiet + [("2026-12-07", 106.0, 110.0, 105.0, 108.0, 1_000_000.0)]
        calm = quiet + [("2026-12-07", 100.0, 101.0, 99.0, 100.2, 300_000.0)]

        class Data:
            feed_used = None

            def daily_bars(self, symbols, days, feed=None):
                Data.feed_used = feed
                return {"GAP": gap, "CALM": calm}

        cases = [{"ticker": "CALM", "as_of": "2026-12-07"}, {"ticker": "GAP", "as_of": "2026-12-07"}]
        self.assertEqual(attach_setups(cases, Data()), 1)
        self.assertEqual(cases[1]["setup"]["name"], "gap_and_go")
        self.assertNotIn("setup", cases[0])
        self.assertEqual(Data.feed_used, "sip")

    def test_no_full_bars_means_no_setups(self):
        from predictors.market_data import MarketDataError, attach_setups

        class Data:
            def daily_bars(self, symbols, days, feed=None):
                raise MarketDataError("HTTP 403")

        logs = []
        self.assertEqual(attach_setups([{"ticker": "X", "as_of": "2026-12-07"}], Data(), logs.append), 0)
        self.assertIn("skipped", logs[0])
