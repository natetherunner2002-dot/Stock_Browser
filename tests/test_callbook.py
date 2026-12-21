import json
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]
import call_book  # noqa: E402
from predictors import callbook as cb  # noqa: E402
from predictors import filings  # noqa: E402
from predictors.council import RiskRules, Taylor  # noqa: E402
from predictors.market_data import _ny_date  # noqa: E402
from taylor_paper import PaperError, approved  # noqa: E402

PRE = datetime(2026, 12, 22, 13, 0, tzinfo=timezone.utc)      # Tue 8:00 AM New York
LATE = datetime(2026, 12, 22, 14, 26, tzinfo=timezone.utc)    # 9:26 AM
EVE = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc)      # Mon 6 PM


def bar(day, o, c, v=2e6):
    return (day, o, max(o, c), min(o, c), c, v)


def weekdays(end, n):
    d, out = datetime.fromisoformat(end), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.strftime("%Y-%m-%d"))
        d -= timedelta(days=1)
    return out[::-1]


class Scoring(unittest.TestCase):
    def test_enters_at_the_next_open_never_one_that_has_passed(self):
        days = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]
        bars = [bar(d, 100 + i, 101 + i) for i, d in enumerate(days)]
        for now, first in ((PRE, "2026-12-22"), (LATE, "2026-12-23"), (EVE, "2026-12-22")):
            c = cb.make_call("Quinn", "earnings", "X", 0.6, now, horizon=1)
            self.assertEqual(cb.result(c, bars, bars)["entered"], first)

    def test_excess_over_the_same_window(self):
        c = cb.make_call("Quinn", "earnings", "X", 0.6, PRE, horizon=2)
        spy = [bar("2026-12-22", 100, 101), bar("2026-12-23", 101, 102)]
        self.assertIsNone(cb.result(c, [], spy[:1]))
        r = cb.result(c, [bar("2026-12-22", 50, 51), bar("2026-12-23", 51, 55)], spy)
        self.assertEqual((r["return_pct"], r["spy_pct"], r["excess_pct"]), (10.0, 2.0, 8.0))
        self.assertAlmostEqual(cb.edge(r), 7.9)
        self.assertAlmostEqual(cb.edge({**r, "p_beat": 0.4}), -8.1)
        self.assertIsNone(cb.edge({**r, "p_beat": 0.51}))
        self.assertAlmostEqual(cb.edge({**r, "p_beat": 0.51, "lean": -1}), -8.1)
        self.assertIsNone(cb.edge({**r, "p_beat": 0.6, "lean": 0}))
        self.assertIn("void", cb.result(c, [bar("2026-12-22", 50, 51)], spy))

    def test_book_keeps_one_call_per_day_and_settles_once(self):
        with tempfile.TemporaryDirectory() as d:
            b = cb.Book(d)
            c = cb.make_call("Quinn", "earnings", "X", 0.6, PRE, horizon=1)
            self.assertEqual(len(b.add([c, {**c, "p_beat": 0.9}])), 1)
            bars = {"X": [bar("2026-12-22", 50, 51)], "SPY": [bar("2026-12-22", 100, 100)]}
            self.assertEqual(len(b.settle(bars)), 1)
            self.assertEqual((b.settle(bars), b.open_calls(), b.add([c])), ([], [], []))

    def rows(self, days, per_day, mean, seed=1):
        rng = random.Random(seed)
        return [{"track": "Setups:breakout", "p_beat": 0.6, "horizon": 5, "entered": f"d{i:03}",
                 "excess_pct": mean + rng.gauss(0, 2)} for i in range(days) for _ in range(per_day)]

    def test_weights_need_many_calls_on_many_days(self):
        def w(*a):
            return cb.weight(cb.grades(self.rows(*a))["Setups:breakout"])
        self.assertEqual(w(5, 200, 3.0), 1.0)      # one great week
        self.assertEqual(w(40, 1, 3.0), 1.0)       # too few calls
        self.assertEqual(w(40, 10, 1.5), 1.5)
        self.assertEqual(w(40, 10, -1.5), 0.0)
        self.assertEqual(w(40, 10, 0.1), 1.0)      # nothing left after costs

    def test_weights_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "w.json"
            none = {"votes": {}, "setups": {}}
            self.assertEqual(cb.load_weights(p, "2026-12-22"), none)
            t = {"Patrick:sheet": {"weight": 1.25, "ready": True}, "Clayton:sheet": {"weight": 0, "ready": True},
                 "Setups:breakout": {"weight": 9, "ready": True}, "Setups:gap_and_go": {"weight": 0, "ready": False}}
            p.write_text(json.dumps({"updated": "2026-12-20", "tracks": t}))
            self.assertEqual(cb.load_weights(p, "2026-12-22"),
                             {"votes": {"Patrick": 1.25, "Clayton": 0.0}, "setups": {"breakout": 1.5}})
            self.assertEqual(cb.load_weights(p, "2026-12-30"), none)   # stale
            t["Patrick:council"] = {"weight": 1.0, "ready": True}      # his real votes outrank the sheet
            p.write_text(json.dumps({"updated": "2026-12-20", "tracks": t}))
            self.assertNotIn("Patrick", cb.load_weights(p, "2026-12-22")["votes"])


class TaylorUsesWeights(unittest.TestCase):
    def test_equal_votes_are_counted_as_before(self):
        t = Taylor()
        self.assertEqual([t.vote_passes(y)[0] for y in ([], ["Patrick"], ["Patrick", "Clayton"])], [False, False, True])

    def test_weighted(self):
        t = Taylor(weights={"votes": {"Clayton": 0.0, "Patrick": 1.5}})
        self.assertTrue(t.vote_passes(["Patrick"])[0])
        self.assertFalse(t.vote_passes(["Matthew", "Clayton"])[0])

    def test_weak_setup_trades_smaller_and_strong_never_over_the_cap(self):
        p = {"setup": "breakout", "side": "BUY", "qty": 1.0, "entry_usd": 100.0}
        rules = RiskRules(budget_usd=1500, max_position_usd=500)
        self.assertAlmostEqual(Taylor(rules, weights={"setups": {"breakout": 0.5}}).scale_setup(p)["qty"], 0.5)
        self.assertIs(Taylor(rules, weights={"setups": {"breakout": 1.5}}).scale_setup(p), p)

    def test_broker_side_rechecks_the_approval(self):
        votes = {"Patrick": {"vote": "yes"}, "Matthew": {"vote": "no"}, "Clayton": {"vote": "no"}}
        rec = {"votes": votes, "rules": {"setup_rules": True}, "vote_weights": {"Patrick": 1.5, "Clayton": 0.0},
               "setup_weights": {}, "trade": {"approved_by": "weighted_vote", "setup": "breakout"}}
        self.assertEqual(approved(rec), "weighted_vote")
        for bad in ({"vote_weights": {}}, {"vote_weights": {"Patrick": 50}},
                    {"trade": {"approved_by": "proven_setup", "setup": "breakout"}}):
            with self.assertRaises(PaperError):
                approved({**rec, **bad})


NEW = "<html><body><p>Revenue rose 9% to $2.4 billion in the third quarter of 2026 compared with last year.</p>" \
      "<p>We now expect a material slowdown in orders from our two largest customers next year.</p></body></html>"
OLD = "<html><body><p>Revenue rose 4% to $2.1 billion in the second quarter of 2026 compared with last year.</p>" \
      "<p>We continue to expect strong demand from all of our customers through the end of next year.</p></body></html>"


class Filings(unittest.TestCase):
    def test_changes_ignore_updated_numbers(self):
        added, gone, reused = filings.changes(filings.to_text(NEW), filings.to_text(OLD))
        self.assertEqual((len(added), len(gone), reused), (1, 1, 0.5))
        self.assertIn("material slowdown", added[0])

    def test_managements_discussion_comes_first(self):
        toc = ["Management's Discussion and Analysis 20", "Quantitative and Qualitative Disclosures About Market Risk 40"]
        body = ["Risk one", "Item 7. Management\u2019s Discussion and Analysis", "Sales", "Margins",
                "Item 7A. Quantitative and Qualitative Disclosures about Market Risk", "Notes"]
        got = filings.discussion_first("\n".join(toc + body)).split("\n")
        self.assertEqual(got[1:3], ["Sales", "Margins"])
        self.assertEqual(sorted(got), sorted(toc + body))

    def test_exhibit_99_only(self):
        sub = ("<DOCUMENT>\n<TYPE>8-K\n<FILENAME>a.htm\n<TEXT><p>cover</p></TEXT>\n</DOCUMENT>"
               "<DOCUMENT>\n<TYPE>EX-99.1\n<FILENAME>b.htm\n<TEXT><p>Record&nbsp;results</p><script>x</script></TEXT>\n</DOCUMENT>"
               "<DOCUMENT>\n<TYPE>GRAPHIC\n<FILENAME>c.jpg\n<TEXT>zzz</TEXT>\n</DOCUMENT>")
        self.assertEqual(filings.exhibit_99(sub), "Record results")

    def test_pairs_each_filing_with_the_previous_comparable_one(self):
        class E(filings.Edgar):
            def get(self, url, tries=3):
                if url == filings.TICKERS_URL:
                    return json.dumps({"0": {"ticker": "GOOG", "cik_str": 1}, "1": {"ticker": "GOOGL", "cik_str": 1}})
                return json.dumps({"filings": {"recent": {
                    "form": ["8-K", "10-Q", "8-K", "8-K", "10-Q"], "items": ["2.02,9.01", "", "5.02", "2.02", ""],
                    "filingDate": ["2026-12-21", "2026-12-21", "2026-12-01", "2026-09-20", "2026-09-21"],
                    "acceptanceDateTime": ["x"] * 5, "accessionNumber": list("abcde"), "primaryDocument": ["d"] * 5}}})
        got = filings.new_filings(E(), ["GOOG", "GOOGL"], "2026-12-19", seen=["b"], log=lambda m: None)
        self.assertEqual([(t, f["acc"], p["acc"]) for t, f, p in got], [("GOOG", "a", "d")])


class Runner(unittest.TestCase):
    def test_budget(self):
        def left(day_hour, own=0.0, others=0.0):
            return round(call_book.allowance(0.9, 3.5, 15, own, others, datetime.fromisoformat(day_hour + ":00+00:00")), 2)
        self.assertEqual(left("2026-12-21T23:00"), 0.9)
        self.assertEqual(left("2026-12-25T23:00", own=3.2), 0.3)          # own weekly cap
        self.assertEqual(left("2026-12-23T23:00", own=1, others=9.4), 0.2)  # Thu + Fri set aside for the others
        self.assertEqual(left("2026-12-23T23:00", own=1, others=12), 0.0)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.jsonl"
            p.write_text("".join(json.dumps({"at": a, "cost_usd": 1}) + "\n" for a in
                                 ("2026-12-20T12:00:00Z", "2026-12-21T12:00:00Z", "2026-12-22T01:00:00Z")))
            self.assertEqual(call_book.week_spend([p], "2026-12-22"), 2)

    def test_a_whole_run_and_its_repeat(self):
        days = weekdays("2026-12-21", 260)
        rng = random.Random(3)

        def series(jump=False):
            px, out = 100.0, []
            for d in days:
                o = px
                px *= 1 + rng.gauss(0, 0.01)
                out.append(bar(d, o, px))
            if jump:
                last = out[-2][4]
                out[-1] = bar(days[-1], last * 1.06, last * 1.08, 9e6)
            return out

        class Data:
            def daily_bars(self, symbols, days, now, feed):
                return {**{s: [] for s in symbols}, "SPY": spy, "AAPL": aapl, "MSFT": msft}

            def news(self, names, start, end, max_pages):
                return [{"symbols": ["MSFT"], "headline": "Microsoft wins approval", "created_at": "x"}]

        class E:
            def ciks(self):
                return {"AAPL": 1, "MSFT": 2}

            def filings(self, cik):
                f = {"cik": cik, "form": "8-K", "kind": "earnings", "accepted": "x", "doc": "d"}
                return [{**f, "filed": "2026-12-21", "acc": "n"}, {**f, "filed": "2026-09-21", "acc": "o"}] if cik == 1 else []

            def text(self, f):
                return "Results. " * 300

        spy, aapl, msft = series(), series(jump=True), series()
        with tempfile.TemporaryDirectory() as d:
            args = SimpleNamespace(store=d, rounds=None, feed="sip", sheet=30, max_filings=8, now=EVE)
            events = []
            new = call_book.run(args, Data(), E(), call_book.MockProvider(), events.append, EVE, log=lambda m: None)
            tracks = {(c["track"], c["symbol"]) for c in new}
            self.assertLessEqual({("Setups:gap_and_go", "AAPL"), ("Dillon:headlines", "MSFT"), ("Quinn:earnings", "AAPL"),
                                  ("Patrick:sheet", "AAPL"), ("Patrick:sheet", "MSFT")}, tracks)
            self.assertTrue((Path(d) / "report.md").exists())
            self.assertEqual(call_book.run(args, Data(), E(), call_book.MockProvider(), events.append, EVE, log=lambda m: None), [])
            self.assertEqual(_ny_date(EVE), "2026-12-21")


if __name__ == "__main__":
    unittest.main()
