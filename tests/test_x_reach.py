"""Tests for X research through Agent Reach. No network, no browser, no paid calls:
    python3 -m unittest discover -s tests
"""
import json
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research import cameron_x, x_reach  # noqa: E402

NOW = datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc)
ALLOW = {"global": {"reuters"}, "company": {"NVDA": {"nvidia"}}}


def snowflake(dt):
    return str((int(dt.timestamp() * 1000) - 1288834974657) << 22)


def row(author, text, hours_ago=2, likes=10, retweets=0):
    pid = snowflake(NOW.replace(hour=14 - hours_ago) if hours_ago < 14 else datetime(2026, 12, 10, tzinfo=timezone.utc))
    return {"id": pid, "author": author, "text": text, "likes": likes, "retweets": retweets, "replies": 0,
            "url": f"https://x.com/i/status/{pid}", "author_verified": False}


class FakeProc:
    def __init__(self, out):
        self.stdout, self.stderr = json.dumps(out), ""


def runner_for(out, calls=None):
    def run(argv, **kw):
        if calls is not None:
            calls.append(argv)
        return FakeProc(out)
    return run


class ReachProviderTest(unittest.TestCase):
    def provider(self, out, calls=None):
        return x_reach.ReachXProvider(runner=runner_for(out, calls), allowlist=ALLOW, now=NOW)

    def test_report_shape_and_fact_split(self):
        calls = []
        rows = [row("Reuters", "Nvidia wins $5B order, company says", likes=500),
                row("nvidia", "Our new chip ships today"),
                row("randomguy", "$NVDA to the moon", likes=900),
                row("spammer", "$NVDA $AMD $TSLA $AAPL $META $GOOG buy now", likes=5000),
                row("oldpost", "$NVDA old news", hours_ago=99)]
        rep = self.provider({"ok": True, "items": rows}, calls).report("nvda")
        q = calls[0]
        self.assertEqual(q[1:3], ["twitter", "search"])
        self.assertIn("$NVDA since:2026-12-14 until:2026-12-16", q[3])
        self.assertEqual(rep["provider"], "reach")
        self.assertEqual(rep["cost_usd"], 0.0)
        self.assertEqual({i["author"] for i in rep["facts"]}, {"Reuters", "nvidia"})
        self.assertEqual([i["author"] for i in rep["speculation"]], ["randomguy"])
        self.assertTrue(all(i["url"].startswith("https://x.com/") and "/i/" not in i["url"]
                            for i in rep["facts"] + rep["speculation"]))
        self.assertIn("1 cashtag-spam", rep["uncertainty"])
        self.assertIn("3 X post(s)", rep["finding"])
        self.assertIn("@randomguy", rep["finding"])  # most engaged

    def test_feeds_daily_round_research(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
        from daily_round import cameron_research
        rep = self.provider({"ok": True, "items": [row("Reuters", "Nvidia news")]}).report("NVDA")
        items = cameron_research(rep)
        self.assertEqual(items[0]["agent"], "Cameron")
        self.assertEqual(len(items), 2)

    def test_error_raises_reach_error(self):
        p = self.provider({"ok": False, "error": {"code": "NEED_LOGIN", "message": "no ct0"}})
        with self.assertRaises(x_reach.ReachError) as e:
            p.report("NVDA")
        self.assertEqual(e.exception.code, "NEED_LOGIN")

    def test_bad_ticker(self):
        with self.assertRaises(ValueError):
            self.provider({"ok": True, "items": []}).report("not a ticker!")


class FakeGrok:
    def __init__(self):
        self.calls, self.lessons = 0, None

    def report(self, ticker, days=1, until=None, **kw):
        self.calls += 1
        return {"provider": "grok", "ticker": ticker, "cost_usd": 0.08}


class FallbackTest(unittest.TestCase):
    def setUp(self):
        x_reach.FallbackXProvider.account_down = None

    tearDown = setUp

    def test_login_failure_falls_back_and_stays_on_grok(self):
        calls, grok = [], FakeGrok()
        bad = x_reach.ReachXProvider(runner=runner_for({"ok": False, "error": {"code": "NEED_LOGIN"}}, calls),
                                     allowlist=ALLOW, now=NOW)
        fb = x_reach.FallbackXProvider(bad, lambda: grok, log=lambda *a: None)
        fb.lessons = "be careful"
        self.assertEqual(fb.report("NVDA")["provider"], "grok")
        self.assertEqual(grok.lessons, "be careful")
        fb2 = x_reach.FallbackXProvider(bad, lambda: grok, log=lambda *a: None)
        fb2.report("AAPL")
        self.assertEqual(len(calls), 1)  # Agent Reach not retried after the login failed
        self.assertEqual(grok.calls, 2)

    def test_success_never_builds_grok(self):
        good = x_reach.ReachXProvider(runner=runner_for({"ok": True, "items": [row("Reuters", "x")]}),
                                      allowlist=ALLOW, now=NOW)
        fb = x_reach.FallbackXProvider(good, lambda: self.fail("Grok should not be built"))
        self.assertEqual(fb.report("NVDA")["provider"], "reach")


class SettingTest(unittest.TestCase):
    def test_x_source(self):
        with mock.patch.dict(os.environ, {"X_SOURCE": "", "X_AUTH_TOKEN": ""}):
            self.assertEqual(x_reach.x_source(), "grok")
        with mock.patch.dict(os.environ, {"X_SOURCE": "auto", "X_AUTH_TOKEN": "abc"}):
            self.assertEqual(x_reach.x_source(), "reach")
        with mock.patch.dict(os.environ, {"X_SOURCE": "grok", "X_AUTH_TOKEN": "abc"}):
            self.assertEqual(x_reach.x_source(), "grok")
            self.assertIsInstance(cameron_x.get_x_provider("grok", api_key="k"), cameron_x.GrokXProvider)
        with mock.patch.dict(os.environ, {"X_SOURCE": "reach"}):
            self.assertIsInstance(cameron_x.get_x_provider("grok", api_key="k"), x_reach.FallbackXProvider)
            self.assertIsInstance(cameron_x.get_x_provider("mock"), cameron_x.MockXProvider)


if __name__ == "__main__":
    unittest.main()
