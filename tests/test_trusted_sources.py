"""Cameron's trusted-source filter. No network, no paid calls:
    python3 -m unittest tests.test_trusted_sources
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research import trusted_sources  # noqa: E402
from research.cameron_x import build_report  # noqa: E402

REUTERS = "https://x.com/Reuters/status/1865000000000000001"
SMALL = "https://x.com/pumpguy99/status/1865000000000000002"
BIG = "https://x.com/bigtrader/status/1865000000000000003"
CO = "https://x.com/acmecorp/status/1865000000000000004"
FAKE = "https://x.com/pumpguy99/status/1865000000000000005"
CITED = {"1865000000000000001", "1865000000000000002", "1865000000000000003",
         "1865000000000000004", "1865000000000000005"}
ALLOW = {"global": {"reuters"}, "company": {"ACME": {"acmecorp"}}}


def item(claim, url, author, followers=None, verified=None):
    return {"claim": claim, "url": url, "posted_at": "2026-12-04T13:00:00Z", "author": author,
            "author_followers": followers, "author_verified": verified}


def reply(facts, speculation=()):
    return {"ticker": "ACME", "finding": "f", "uncertainty": "u", "facts": list(facts), "speculation": list(speculation)}


def run(facts, speculation=(), mode="downgrade"):
    return build_report(reply(facts, speculation), "ACME", CITED, model="m", cost=0, window=None,
                        source_mode=mode, allowlist=ALLOW)


class TrustedSourceTests(unittest.TestCase):
    def test_allowlisted_outlet_stays_fact(self):
        r = run([item("ACME recalls product", REUTERS, "@reuters", 25_000_000, True)])
        self.assertEqual(len(r["facts"]), 1)
        self.assertEqual(r["facts"][0]["source_tier"], "trusted")
        self.assertEqual(r["source_check"]["facts_downgraded"], 0)
        self.assertNotIn("Source check", r["uncertainty"])

    def test_company_account_trusted_only_for_its_ticker(self):
        r = run([item("We sold out", CO, "acmecorp")])
        self.assertEqual(r["facts"][0]["source_tier"], "trusted")
        r2 = build_report({**reply([item("We sold out", CO, "acmecorp")]), "ticker": "OTHR"}, "OTHR", CITED,
                          model="m", cost=0, window=None, allowlist=ALLOW)
        self.assertEqual(r2["facts"], [])

    def test_small_account_fact_downgraded(self):
        r = run([item("ACME is being acquired!", SMALL, "pumpguy99", 312, False)])
        self.assertEqual(r["facts"], [])
        self.assertEqual(r["speculation"][0]["claim"], "ACME is being acquired!")
        self.assertTrue(r["speculation"][0]["unconfirmed"])
        self.assertEqual(r["source_check"]["facts_downgraded"], 1)
        self.assertIn("moved to speculation", r["uncertainty"])
        self.assertIn("no fact is confirmed", r["uncertainty"])

    def test_unknown_profile_is_unvetted(self):
        r = run([item("x", SMALL, "pumpguy99")])
        self.assertEqual(r["speculation"][0]["source_tier"], "unvetted")

    def test_large_verified_account_is_established(self):
        r = run([item("x", BIG, "bigtrader", 450_000, True)])
        self.assertEqual(r["facts"][0]["source_tier"], "established")
        self.assertIn("no fact is confirmed", r["uncertainty"])  # established is not trusted

    def test_large_but_unverified_or_verified_but_small(self):
        r = run([item("a", BIG, "bigtrader", 450_000, False), item("b", SMALL, "pumpguy99", 900, True)])
        self.assertEqual(r["facts"], [])
        self.assertEqual(r["source_check"]["facts_downgraded"], 2)

    def test_stranger_post_credited_to_outlet_is_unvetted(self):
        # Grok (or a post tricking it) names Reuters as author of a post whose link is someone else's
        r = run([item("ACME bankrupt", FAKE, "Reuters", 25_000_000, True)])
        self.assertEqual(r["facts"], [])
        self.assertEqual(r["speculation"][0]["source_tier"], "unvetted")

    def test_bogus_profile_fields_ignored(self):
        r = run([item("x", BIG, "bigtrader", "a million", "yes")])
        self.assertIsNone(r["speculation"][0]["author_followers"])
        self.assertIsNone(r["speculation"][0]["author_verified"])
        r = run([item("x", BIG, "bigtrader", True, True)])  # bool is not a count
        self.assertEqual(r["facts"], [])

    def test_strict_drops_unvetted_everywhere(self):
        r = run([item("a", REUTERS, "Reuters"), item("b", SMALL, "pumpguy99")],
                [item("to the moon", BIG, "bigtrader", 10, False)], mode="strict")
        self.assertEqual([i["author"] for i in r["facts"]], ["Reuters"])
        self.assertEqual(r["speculation"], [])
        self.assertEqual(r["source_check"]["dropped"], 2)
        self.assertEqual(r["source_links"], [REUTERS])

    def test_off_keeps_everything_but_tags(self):
        r = run([item("b", SMALL, "pumpguy99")], mode="off")
        self.assertEqual(r["facts"][0]["source_tier"], "unvetted")
        self.assertNotIn("Source check", r["uncertainty"])

    def test_bad_mode(self):
        with self.assertRaises(ValueError):
            run([], mode="loose")

    def test_default_list_loads(self):
        allow = trusted_sources.load_allowlist()
        self.assertIn("reuters", allow["global"])
        self.assertIn("secgov", allow["global"])


if __name__ == "__main__":
    unittest.main()
