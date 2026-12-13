"""Tests for Chase's X watch. No network, no paid calls."""
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research import chase_x  # noqa: E402
from research.cameron_x import SpendCap, SpendCapError  # noqa: E402


def snowflake(dt):
    ms = int(dt.timestamp() * 1000) - 1288834974657
    return str(ms << 22)


NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
PID = snowflake(datetime(2026, 12, 14, 3, 0, tzinfo=timezone.utc))
OLD = snowflake(datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc))
ACCTS = [{"handle": "elonmusk", "who": "Elon Musk"}, {"handle": "realDonaldTrump", "who": "Donald Trump"}]


def post(handle="elonmusk", pid=PID, **over):
    p = {"author": handle, "url": f"https://x.com/{handle}/status/{pid}", "posted_at": "2026-12-14T03:00:00Z",
         "claim": "Tesla robotaxi expands to 10 cities.", "tickers": ["$tsla"], "sectors": ["autos"],
         "direction": "up", "impact": "high"}
    p.update(over)
    return p


def response(posts, cited):
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(
        {"summary": "Musk hyped robotaxi.", "uncertainty": "One post.", "posts": posts}),
        "annotations": [{"type": "url_citation", "url": u} for u in cited]}]}],
        "usage": {"cost_in_usd_ticks": 1_200_000_000}}  # $0.12


class FakeRes(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class ChaseXTests(unittest.TestCase):
    def test_accounts_file_fits_xai_limit(self):
        accts = chase_x.load_accounts()
        self.assertLessEqual(len(accts), 20)
        self.assertIn("realDonaldTrump", [a["handle"] for a in accts])
        self.assertIn("elonmusk", [a["handle"] for a in accts])

    def test_checks_drop_invented_offlist_and_old_posts(self):
        w = chase_x.window_for(NOW)
        good = post()
        offlist = post(handle="randomguy", pid=snowflake(datetime(2026, 12, 14, 4, tzinfo=timezone.utc)))
        invented = post(pid=snowflake(datetime(2026, 12, 14, 5, tzinfo=timezone.utc)))
        old = post(pid=OLD)
        cited = {PID, offlist["url"].rsplit("/", 1)[1], OLD}
        scan = chase_x.build_scan({"summary": "s", "posts": [good, offlist, invented, old]}, ACCTS, cited, w, 0.1, "m")
        self.assertEqual([p["id"] for p in scan["posts"]], [PID])
        self.assertEqual(scan["posts"][0]["tickers"], ["TSLA"])
        self.assertEqual(scan["dropped"], {"author not on the watch list": 1, "not in Grok's search results": 1,
                                           "outside the window": 1})

    def test_paid_call_sends_handles_and_logs_spend(self):
        with tempfile.TemporaryDirectory() as d:
            sent = {}

            def opener(req, timeout):
                sent["body"] = json.loads(req.data)
                return FakeRes(json.dumps(response([post()], [post()["url"]])).encode())

            cap = SpendCap(run_limit=0.40, total_limit=20, reserve=0.30, log_path=f"{d}/spend.jsonl")
            g = chase_x.GrokChaseX(ACCTS, api_key="k", cap=cap, allow_spend=True, opener=opener)
            scan = g.scan(chase_x.window_for(NOW))
            tool = sent["body"]["tools"][0]
            self.assertEqual(tool["allowed_x_handles"], ["elonmusk", "realDonaldTrump"])
            self.assertEqual(len(scan["posts"]), 1)
            self.assertAlmostEqual(cap.total_spent(), 0.12)
            with self.assertRaises(SpendCapError):  # second call would pass the $0.40 run cap
                g.scan(chase_x.window_for(NOW))

    def test_refuses_without_allow_spend(self):
        g = chase_x.GrokChaseX(ACCTS, api_key="k", allow_spend=False)
        with self.assertRaises(SpendCapError):
            g.scan(chase_x.window_for(NOW))

    def test_event_is_research_only(self):
        p, _ = chase_x.clean_post(post(), {"elonmusk": "elonmusk"}, {PID}, chase_x.window_for(NOW))
        ev = chase_x.to_event(p)
        self.assertEqual(ev["type"], "research")
        self.assertEqual(ev["agent"], "Chase")
        self.assertEqual(ev["symbols"], ["TSLA"])
        self.assertNotIn("side", ev)

    def test_score_from_next_open_vs_spy(self):
        import numpy as np
        from types import SimpleNamespace
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
        import chase_x_watch as w
        dates = ["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21"]
        O = np.array([[100.0] * 7]); C = np.array([[100, 110, 110, 110, 110, 120, 120.0]])
        m = SimpleNamespace(dates=dates, si={"TSLA": 0}, O=O, C=C, spy_O=np.full(7, 100.0), spy_C=np.full(7, 101.0))
        # 03:00 UTC Dec 14 = 10 PM ET Dec 13 (a Sunday): enters Monday Dec 14 open
        n = {"posted_at": "2026-12-14T03:00:00Z", "tickers": ["TSLA"], "direction": "up"}
        w.score([n], m)
        r = n["scores"]["TSLA"]
        self.assertEqual(r["entry_day"], "2026-12-14")
        self.assertEqual(r["1d_vs_spy"], 9.0)
        self.assertEqual(r["5d"], 20.0)
        self.assertTrue(r["5d_right"])
        # posted during the session: enters the next open
        n2 = {"posted_at": "2026-12-14T16:00:00Z", "tickers": ["TSLA"], "direction": "down"}
        w.score([n2], m)
        self.assertEqual(n2["scores"]["TSLA"]["entry_day"], "2026-12-15")
        self.assertTrue(n2["scores"]["TSLA"]["1d_right"] is False)


if __name__ == "__main__":
    unittest.main()
