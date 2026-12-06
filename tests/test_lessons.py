"""The lessons memory: evidence thresholds, fading, calibration, Clayton's walk-forward threshold, prompts."""
import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors import lessons  # noqa: E402
from predictors.council import DebateAgent  # noqa: E402


def result(day, ticker="NVDA", run=None, *, patrick_mode="claude", correct=True, category="sound_reasoning",
           prob=0.55, profitable=True, z=None, actual="up", clayton_action="abstain", cameron=None,
           proposal_from="stats", hyp="Check the pre-market move first."):
    run = run or f"{ticker}-{day}-{prob}-{category}-{z}"
    learn = {"modes": {"Patrick": patrick_mode, "Cameron": "grok" if cameron else "off", "Matthew": "mock"},
             "proposal_from": proposal_from}
    if z is not None:
        learn.update(clayton_z=z, clayton_enough=True)
    if cameron:
        learn["cameron"] = cameron
    return {"run_id": run, "ticker": ticker, "proposal": {"side": "BUY"},
            "arguments": {"Patrick": {"probability": prob}},
            "stats": {"action": clayton_action},
            "outcome": {"date": day, "proposed_trade_pnl_usd": 1.0 if profitable else -1.0},
            "scores": {"Patrick": {"vote": "yes", "vote_correct": correct, "trade_profitable": profitable},
                       "Clayton": {"actual_direction": actual, "direction_correct": actual == "up"}},
            "reviews": {"Patrick": {"category": category, "diagnosis_confidence": 0.7,
                                    "improvement_hypothesis": hyp}},
            "learning": learn}


def days(start, n):
    d = date.fromisoformat(start)
    return [(d + timedelta(days=i)).isoformat() for i in range(n)]


class LessonsTest(unittest.TestCase):
    def test_one_bad_day_teaches_nothing(self):
        rs = [result("2026-12-07", run=f"r{i}", correct=False, category="already_priced_in") for i in range(5)]
        store, _ = lessons.rebuild(rs, None, "2026-12-07")
        l = store["lessons"]["Patrick:review:already_priced_in"]
        self.assertEqual(l["status"], "candidate")  # 5 cases but one day
        self.assertEqual(lessons.prompt_block(store, "Patrick"), "")

    def test_repeated_mistake_becomes_a_lesson_then_fades(self):
        rs = [result(d, correct=False, category="already_priced_in", hyp=f"hyp {d}") for d in days("2026-12-07", 3)]
        store, changes = lessons.rebuild(rs, None, "2026-12-09")
        l = store["lessons"]["Patrick:review:already_priced_in"]
        self.assertEqual(l["status"], "active")
        self.assertIn("hyp 2026-12-09", l["text"])
        self.assertTrue(any(c["change"] == "activated" for c in changes))
        self.assertEqual(store["version"], 1)
        block = lessons.prompt_block(store, "Patrick")
        self.assertIn("already moved", block)
        self.assertIn("lessons v1", block)
        # Same data a day later: no change, no new version.
        store2, changes2 = lessons.rebuild(rs, store, "2026-12-10")
        self.assertEqual(changes2, [])
        self.assertEqual(store2["version"], 1)
        # Two months on with no repeat, the evidence has faded and the lesson retires.
        store3, changes3 = lessons.rebuild(rs, store2, "2027-02-10")
        self.assertEqual(store3["lessons"]["Patrick:review:already_priced_in"]["status"], "retired")
        self.assertEqual(store3["version"], 2)

    def test_practice_and_mock_rounds_never_count(self):
        rs = [result(d, ticker="ACME", correct=False, category="flawed_assumption") for d in days("2026-12-07", 4)]
        rs += [result(d, patrick_mode="mock", correct=False, category="flawed_assumption") for d in days("2026-12-07", 4)]
        store, _ = lessons.rebuild(rs, None, "2026-12-11")
        self.assertEqual(store["lessons"], {})

    def test_right_calls_and_low_confidence_diagnoses_are_not_mistakes(self):
        rs = [result(d, correct=True, category="already_priced_in") for d in days("2026-12-07", 4)]
        store, _ = lessons.rebuild(rs, None, "2026-12-11")
        self.assertEqual(store["lessons"], {})

    def test_overconfidence_lesson_lives_only_while_the_gap_does(self):
        rs = [result(d, run=f"a{d}{i}", prob=0.7, profitable=(i == 0)) for d in days("2026-12-07", 3) for i in range(2)]
        store, _ = lessons.rebuild(rs, None, "2026-12-10")
        l = store["lessons"]["Patrick:calibration:over"]
        self.assertEqual(l["status"], "active")
        self.assertIn("50%", l["text"])
        good = [result(d, run=f"b{d}{i}", prob=0.7, profitable=True) for d in days("2026-12-10", 5) for i in range(3)]
        store2, changes = lessons.rebuild(rs + good, store, "2026-12-15")
        self.assertEqual(store2["lessons"]["Patrick:calibration:over"]["status"], "retired")
        self.assertTrue(any(c["change"] == "retired" for c in changes))

    def test_cameron_hype_lesson(self):
        cam = {"items": 4, "speculation": 4, "unvetted": 3}
        rs = [result(d, cameron=cam, proposal_from="research", profitable=False) for d in days("2026-12-07", 3)]
        store, _ = lessons.rebuild(rs, None, "2026-12-09")
        self.assertEqual(store["lessons"]["Cameron:hype"]["status"], "active")
        self.assertIn("hype", lessons.prompt_block(store, "Cameron"))

    def test_matthew_reads_lessons_but_dillon_does_not(self):
        store = lessons.empty_store()
        store["lessons"]["Matthew:x"] = {"id": "Matthew:x", "agent": "Matthew", "status": "active", "weight": 3,
                                         "text": "t", "cases": 3}
        store["lessons"]["Dillon:x"] = {**store["lessons"]["Matthew:x"], "id": "Dillon:x", "agent": "Dillon"}
        self.assertIn("t", lessons.prompt_block(store, "Matthew"))
        self.assertEqual(lessons.prompt_block(store, "Dillon"), "")
        notes = lessons.towers_notes(store, [])
        self.assertTrue(any(n["agent"] == "Dillon" and "not fed" in n["text"] for n in notes))

    def test_clayton_threshold_needs_data_and_walk_forward_agreement(self):
        # Small |z| calls are coin flips, bigger ones are right: raising the threshold should win.
        def batch(start, n):
            out = []
            for i, d in enumerate(days(start, n)):
                small = i % 2 == 0
                z = 0.12 if small else 0.3
                actual = ("up" if i % 4 == 0 else "down") if small else "up"
                out.append(result(d, run=f"z{d}", z=z, actual=actual))
            return out
        few = batch("2026-12-01", 20)
        store, _ = lessons.rebuild(few, None, "2026-12-21")
        self.assertEqual(store["settings"]["Clayton"]["z_call"], lessons.BASE_Z_CALL)  # too few rounds
        many = batch("2026-12-01", 60)
        store, changes = lessons.rebuild(many, None, "2027-01-31")
        cs = store["settings"]["Clayton"]
        self.assertAlmostEqual(cs["z_call"], lessons.BASE_Z_CALL + lessons.Z_STEP)
        self.assertEqual(len(cs["history"]), 1)
        self.assertTrue(any(c["change"] == "setting" for c in changes))
        # Cooldown: the very next day it does not move again.
        store2, _ = lessons.rebuild(many, store, "2027-02-01")
        self.assertEqual(len(store2["settings"]["Clayton"]["history"]), 1)

    def test_clayton_keeps_threshold_when_newer_rounds_disagree(self):
        rs = []
        for i, d in enumerate(days("2026-12-01", 60)):
            small = i % 2 == 0
            if i < 40:   # older: small-z calls are bad
                actual = ("up" if i % 4 == 0 else "down") if small else "up"
            else:        # newer: small-z calls are good, big ones bad
                actual = "up" if small else ("up" if i % 4 == 1 else "down")
            rs.append(result(d, run=f"y{d}", z=0.12 if small else 0.3, actual=actual))
        store, _ = lessons.rebuild(rs, None, "2027-01-31")
        self.assertEqual(store["settings"]["Clayton"]["z_call"], lessons.BASE_Z_CALL)

    def test_update_saves_and_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in days("2026-12-07", 3):
                (root / "settled" / d).mkdir(parents=True)
                (root / "settled" / d / "r.json").write_text(json.dumps(
                    result(d, correct=False, category="overlooked_information")))
            store, changes = lessons.update(root, "2026-12-09")
            self.assertTrue((root / "lessons.json").exists())
            log = [json.loads(x) for x in (root / "lessons_log.jsonl").read_text().splitlines()]
            self.assertEqual(len(log), len(changes))
            self.assertEqual(lessons.load(root)["version"], 1)
            self.assertEqual(lessons.trend(store, "Patrick"), [("2026-W50", 0, 3)])

    def test_debate_prompt_includes_lessons(self):
        seen = {}

        class P:
            def generate(self, req):
                seen["prompt"] = req.prompt
                return json.dumps({"stance": "for", "points": ["x"], "risks": [], "assumptions": ["a"],
                                   "probability": 0.5, "expected_return_pct": 0.1, "confidence": 0.6,
                                   "worth_voting": True, "pass_reason": "", "summary": "s"})
        a = DebateAgent("Patrick", P())
        a.lessons = "Lessons from your own past calls: - check the gap"
        case = {"prior_closes_usd": [10, 11], "research": []}
        prop = {"side": "BUY", "qty": 1, "symbol": "X", "entry_usd": 11, "horizon": "h", "stop_loss_pct": 5, "why": "w"}
        stats = {"direction": "up", "forecast_usd": 11.1, "expected_return_pct": 0.5, "probability": 0.5,
                 "supporting_evidence": [], "summary": "s"}
        a.argue(case, prop, stats)
        self.assertIn("check the gap", seen["prompt"])


if __name__ == "__main__":
    unittest.main()
