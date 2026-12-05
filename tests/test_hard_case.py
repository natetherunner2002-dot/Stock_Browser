import unittest

from predictors.market_data import MarketDataError, bars_through
from research.cameron_x import GrokXProvider, drop_items_after


class HardCaseTest(unittest.TestCase):
    def test_bars_cut_at_decision_plus_one(self):
        bars = [("2026-11-26", 1.0), ("2026-11-27", 2.0), ("2026-11-30", 3.0), ("2026-12-01", 4.0), ("2026-12-02", 5.0)]
        self.assertEqual(bars_through(bars, "2026-11-30")[-2:], [("2026-11-30", 3.0), ("2026-12-01", 4.0)])
        with self.assertRaises(MarketDataError):
            bars_through(bars, "2026-11-28")  # weekend
        with self.assertRaises(MarketDataError):
            bars_through(bars, "2026-12-02")  # no outcome yet

    def test_grok_window_ends_before_decision_day(self):
        body, window = GrokXProvider(api_key="x").request_body("RBRK", 5, until="2026-11-30")
        self.assertEqual(window, {"from": "2026-11-25", "to": "2026-11-30"})
        self.assertEqual(body["tools"][0]["to_date"], "2026-11-30")

    def test_late_or_undated_posts_dropped(self):
        item = lambda at: {"claim": "c", "url": f"https://x.com/a/status/{len(at) + 10000}", "posted_at": at, "author": "a"}
        rep = {"facts": [item("2026-11-29T20:00:00Z"), item("2026-11-30T22:00:00Z")], "speculation": [item("")],
               "uncertainty": "u"}
        out = drop_items_after(rep, "2026-11-30")
        self.assertEqual([i["posted_at"] for i in out["facts"]], ["2026-11-29T20:00:00Z"])
        self.assertEqual(out["speculation"], [])
        self.assertIn("2 post(s) dropped", out["uncertainty"])


if __name__ == "__main__":
    unittest.main()
