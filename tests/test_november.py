import json
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from examples import call_book, november_test as nov
from predictors import filings
from predictors.callbook import read_jsonl
from tests.test_callbook import bar, weekdays

DAYS = [d for d in weekdays("2026-12-21", 300) if d != "2026-11-26"]


def flat(p=20.0):
    return [bar(d, p, p, 1e6) for d in DAYS]


class November(unittest.TestCase):
    def test_prices_as_seen_then(self):
        raw = [bar("2026-11-02", 10, 10, 100), bar("2026-11-03", 10, 10, 100)]
        adj = [bar("2026-11-02", 40, 40, 25), bar("2026-11-03", 40, 40, 25), bar("2026-11-04", 44, 44, 25)]   # later 1:4
        self.assertEqual(nov.as_known(adj, raw, "2026-11-03"), raw)
        self.assertEqual(nov.as_known(adj, raw, "2026-11-04"), [])

    def test_sample_and_reading_use_nothing_later(self):
        def f(c, day, acc, form="10-Q"):
            return {"cik": c, "form": form, "kind": "report", "filed": day, "accepted": day, "doc": "d", "sic": "1", "acc": acc}
        hist = {1: [f(1, "2026-12-01", "late"), f(1, "2026-11-04", "a"), f(1, "2026-08-04", "a0")],
                2: [f(2, "2026-11-20", "b"), f(2, "2026-08-04", "b0")],
                3: [f(3, "2026-11-23", "c"), f(3, "2026-08-04", "c0")]}
        edgar = SimpleNamespace(filings=hist.get)
        docs = {"new": "n", "old": "o", "reused": 0.5}
        adj = {t: flat() for t in ("AA", "BB", "CC", "IWM", "SPY")}
        adj["AA"] = [bar(d, *((20, 20) if d <= "2026-11-04" else (99, 99)), 1e6) for d in DAYS]
        with mock.patch.object(filings, "compare", lambda *a: docs):
            s = nov.pick(edgar, DAYS, {"2026-11-04": {1: {"10-Q"}}, "2026-11-20": {2: {"10-Q"}}},
                         {1: "AA", 2: "BB", 3: "CC"}, dict.fromkeys((1, 2, 3), 25e6), adj, adj, log=lambda m: None)
            self.assertEqual(sorted((x["ticker"], x["filing"]["acc"], x["morning"], x["bars_to"]) for x in s),
                             [("AA", "a", "2026-11-05", "2026-11-04"), ("BB", "b", "2026-11-23", "2026-11-20")])
            root = Path(tempfile.mkdtemp())
            (root / "sample.json").write_text(json.dumps(s))
            prompts = []

            class P(call_book.MockProvider):
                def generate(self, r):
                    prompts.append(r.prompt)
                    return json.dumps({"known": []}) if r.task == "recall" else super().generate(r)
            data = SimpleNamespace(daily_bars=lambda syms, **k: {t: adj[t] for t in syms})
            nov.read(root, P(), edgar, data, log=lambda m: None)
            nov.read(root, P(), edgar, data, log=lambda m: None)   # a restart repeats nothing
        self.assertEqual(len(prompts), 3)
        self.assertFalse(any("$99" in p or "2026-12" in p for p in prompts[1:]))
        calls = read_jsonl(root / "calls.jsonl")
        self.assertEqual({(c["track"], c["entry_day"], c["entry_inclusive"]) for c in calls},
                         {("Quinn:november", "2026-11-05", True), ("Quinn:november", "2026-11-23", True)})
        nov.grade(root, data, log=lambda m: None)
        self.assertEqual({c["closed"] for c in read_jsonl(root / "graded.jsonl")} >= {"2026-12-21"}, True)

    def test_judge(self):
        rng = random.Random(3)

        def calls(skill):
            out = []
            for i in range(100):
                x = rng.gauss(-4, 15)   # the whole group trails: shared drift must not look like skill
                lean = (1 if x > -4 else -1) if rng.random() < skill else rng.choice((1, -1))
                out.append({"entered": DAYS[-34 + i % 15], "lean": lean, "excess_pct": x, "vs_spy_pct": x, "cost_pct": 0.75,
                            "p_beat": 0.5, "form": "10-Q"})
            return out
        self.assertEqual(nov.judge(calls(0.6), 500)["verdict"], "promising")
        lucky = sum(nov.judge(calls(0), 200)["verdict"] == "promising" for _ in range(40))
        self.assertLess(lucky, 10)
        short = [{**c, "lean": -1} for c in calls(0)]
        self.assertEqual(nov.judge(short, 200)["luck"], 1.0)
