"""Chase's X watch through Agent Reach + Haiku. No network, no browser, no paid calls."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research import chase_x, chase_x_reach, x_reach  # noqa: E402
from research.cameron_x import SpendCap  # noqa: E402

NOW = datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc)
ACCTS = [{"handle": "elonmusk", "who": "Elon Musk", "why": ""}, {"handle": "SecScottBessent", "who": "Bessent", "why": ""}]


def sid(hour):
    return str((int(NOW.replace(hour=hour).timestamp() * 1000) - 1288834974657) << 22)


ROWS = [{"id": sid(12), "author": "elonmusk", "text": "Tesla robotaxi expands to 10 cities", "likes": 9},
        {"id": sid(11), "author": "SecScottBessent", "text": "New tariff deal with Japan", "likes": 5},
        {"id": sid(10), "author": "stranger", "text": "buy TSLA", "likes": 1}]


class FakeClient:
    def __init__(self, reply):
        self.reply, self.kw = reply, None
        self.messages = self

    def create(self, **kw):
        self.kw = kw
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(self.reply))],
                               usage=SimpleNamespace(input_tokens=5000, output_tokens=800))


def runner(argv, **kw):
    return SimpleNamespace(stdout=json.dumps({"ok": True, "items": ROWS}), stderr="")


class ChaseReachTest(unittest.TestCase):
    def test_scan_checks_posts_like_grok(self):
        e, b, s = (f"https://x.com/elonmusk/status/{sid(12)}", f"https://x.com/SecScottBessent/status/{sid(11)}",
                   f"https://x.com/stranger/status/{sid(10)}")
        reply = {"summary": "Tesla and tariffs.", "uncertainty": "",
                 "posts": [{"author": "elonmusk", "url": e, "posted_at": "x", "claim": "Robotaxi expands", "tickers": ["TSLA"],
                            "sectors": ["autos"], "direction": "up", "impact": "high"},
                           {"author": "SecScottBessent", "url": b, "posted_at": "x", "claim": "Japan deal", "tickers": [],
                            "sectors": ["whole market"], "direction": "up", "impact": "medium"},
                           {"author": "stranger", "url": s, "posted_at": "x", "claim": "buy", "tickers": ["TSLA"],
                            "sectors": [], "direction": "up", "impact": "low"},
                           {"author": "elonmusk", "url": "https://x.com/elonmusk/status/1999999999999999999", "posted_at": "x",
                            "claim": "invented", "tickers": [], "sectors": [], "direction": "up", "impact": "low"}]}
        with tempfile.TemporaryDirectory() as d:
            cap = SpendCap(run_limit=0.40, total_limit=20, reserve=0.05, log_path=f"{d}/spend.jsonl")
            client = FakeClient(reply)
            judge = chase_x_reach.HaikuJudge(cap, allow_spend=True, client=client)
            reach = x_reach.ReachXProvider(runner=runner, now=NOW)
            scan = chase_x_reach.ReachChaseX(ACCTS, judge, reach=reach).scan(chase_x.window_for(NOW))
            self.assertEqual(client.kw["model"], "claude-haiku-5-5")
            self.assertIn("from:elonmusk OR from:SecScottBessent", runner_q(reach))
            self.assertEqual([p["author"] for p in scan["posts"]], ["elonmusk", "SecScottBessent"])
            self.assertEqual(scan["dropped"], {"author not on the watch list": 1, "not in Grok's search results": 1})
            self.assertLess(scan["cost_usd"], 0.01)
            self.assertTrue(Path(f"{d}/spend.jsonl").exists())

    def test_needs_allow_spend(self):
        judge = chase_x_reach.HaikuJudge(SpendCap(log_path=None), allow_spend=False, client=FakeClient({}))
        reach = x_reach.ReachXProvider(runner=runner, now=NOW)
        with self.assertRaises(chase_x_reach.SpendCapError):
            chase_x_reach.ReachChaseX(ACCTS, judge, reach=reach).scan(chase_x.window_for(NOW))


def runner_q(reach):
    calls = []
    reach.runner = lambda argv, **kw: (calls.append(argv), runner(argv))[1]
    reach.posts("(from:elonmusk OR from:SecScottBessent)", NOW.replace(hour=0), NOW)
    return calls[0][3]


if __name__ == "__main__":
    unittest.main()
