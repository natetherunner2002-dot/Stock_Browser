import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from predictors import report_feedback as rf  # noqa: E402
from research import cameron_x  # noqa: E402

CARD = {"rubric": "v1", "week_ending": "2026-12-12", "agents": {
    "Patrick": {"grade": "D", "score": 68.2, "weakest": [{"metric": "calibration", "value": "Brier 0.258", "score": 59}],
                "advice": ["Keep your chances near the base rate unless confirmed evidence says otherwise."]},
    "Clayton": {"grade": "F", "score": 58, "weakest": [{"metric": "magnitude", "value": "avg miss 3.04%", "score": 39}],
                "advice": ["Abstain more."]},
    "Taylor": {"grade": "I", "score": 55, "weakest": [], "advice": []}}}


class ReportFeedbackTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        Path(self.dir.name, rf.FEEDBACK_FILE).write_text(json.dumps(CARD))
        self.fb = rf.load(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def test_fed_agent_gets_grade_and_advice(self):
        block = rf.prompt_block(self.fb, "Patrick", "2026-12-14")
        self.assertIn("D (68/100", block)
        self.assertIn("calibration (Brier 0.258, scored 59)", block)
        self.assertIn("base rate", block)

    def test_unfed_or_missing_agents_get_nothing(self):
        self.assertEqual(rf.prompt_block(self.fb, "Clayton", "2026-12-14"), "")  # code, not a prompt
        self.assertEqual(rf.prompt_block(self.fb, "Cameron", "2026-12-14"), "")  # no card for him

    def test_stale_or_missing_card_is_ignored(self):
        self.assertEqual(rf.prompt_block(self.fb, "Patrick", "2026-12-30"), "")
        self.assertEqual(rf.towers_notes(self.fb, "2026-12-30"), [])
        self.assertEqual(rf.load(self.dir.name + "/nope"), {})

    def test_towers_notes_for_every_graded_agent(self):
        notes = {n["agent"]: n["text"] for n in rf.towers_notes(self.fb, "2026-12-12")}
        self.assertEqual(set(notes), {"Patrick", "Clayton", "Taylor"})
        self.assertIn("shown only", notes["Clayton"])
        self.assertNotIn("shown only", notes["Patrick"])

    def test_join_skips_empty(self):
        self.assertEqual(rf.join("", "a", "", "b"), "a\n\nb")


class CameronItemUncertaintyTest(unittest.TestCase):
    def test_every_tier_states_uncertainty(self):
        for tier in ("trusted", "established", "unvetted", None):
            for kind in ("Fact", "Speculation"):
                text = cameron_x.item_uncertainty({"source_tier": tier}, kind)
                self.assertTrue(text)
                self.assertEqual("opinion" in text, kind == "Speculation")
        self.assertIn("hearsay", cameron_x.item_uncertainty({"unconfirmed": True, "source_tier": "trusted"}, "Fact"))

    def test_daily_round_items_carry_it(self):
        import daily_round
        report = {"ticker": "EOG", "source": "X via Grok x_search", "timestamp": "2026-12-11T18:00:00Z",
                  "finding": "f", "uncertainty": "u", "source_links": [],
                  "facts": [], "speculation": [{"claim": "on radar", "url": "https://x.com/a/status/1", "author": "a",
                                                "posted_at": "2026-12-11", "source_tier": "unvetted", "unconfirmed": True}]}
        items = daily_round.cameron_research(report)
        self.assertTrue(all(i.get("uncertainty") for i in items))


if __name__ == "__main__":
    unittest.main()
