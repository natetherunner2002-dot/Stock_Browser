"""The report card's Learning section (informational; it changes no grade)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reports"))
import report_card  # noqa: E402


class LearningSectionTest(unittest.TestCase):
    def test_trend_lessons_and_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = {"version": 2, "record": {"Patrick": {"2026-W49": {"n": 4, "right": 1}, "2026-W50": {"n": 5, "right": 3}}},
                     "lessons": {"Patrick:x": {"agent": "Patrick", "status": "active", "text": "Check the gap.", "cases": 3,
                                               "weight": 2.5},
                                 "Matthew:y": {"agent": "Matthew", "status": "active", "text": "Bear note.", "cases": 3}},
                     "settings": {"Clayton": {"z_call": 0.15, "live_record": {"right": 6, "calls": 10}}}}
            p = Path(tmp) / "lessons.json"
            p.write_text(json.dumps(store))
            (Path(tmp) / "lessons_log.jsonl").write_text(
                json.dumps({"at": "2026-12-09", "change": "activated", "lesson": "Patrick:x", "why": "3 cases"}) + "\n"
                + json.dumps({"at": "2026-11-01", "change": "new", "lesson": "old", "why": "old"}) + "\n")
            import datetime as dt
            end = int(dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc).timestamp() * 1000)
            text = report_card.learning_section(str(p), end - 7 * 86400_000, end)
            self.assertIn("W49 1/4 (25%) → W50 3/5 (60%)", text)
            self.assertIn("Check the gap.", text)
            self.assertIn("not fed lessons", text)
            self.assertIn("0.15 volatilities; live buy/sell calls right 6 of 10", text)
            self.assertIn("activated Patrick:x", text)
            self.assertNotIn("old", text.split("Changes this week")[1])


if __name__ == "__main__":
    unittest.main()
