"""Clayton's tuning test: no lookahead, and the scoring arithmetic. No network."""
import math
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from predictors import clayton_tuning as ct  # noqa: E402


def bars(n, seed, start="2023-01-02"):
    from datetime import date, timedelta
    rng = random.Random(seed)
    d, out, c = date.fromisoformat(start), [], 100.0
    while len(out) < n:
        if d.weekday() < 5:
            c *= math.exp(rng.gauss(0.03, 1.5) / 100)
            out.append((d.isoformat(), round(c, 2)))
        d += timedelta(days=1)
    return out


class TuningTests(unittest.TestCase):
    def test_no_lookahead(self):
        """Changing prices after a decision day must not change that day's features."""
        a, spy = bars(400, 1), bars(400, 2)
        b = a[:330] + [(d, c * 3) for d, c in a[330:]]
        spy_b = spy[:330] + [(d, c * 0.5) for d, c in spy[330:]]
        sa = ct._symbol_samples(("X", a, spy, 1, 0))
        sb = ct._symbol_samples(("X", b, spy_b, 1, 0))
        for x, y in zip(sa, sb):
            if x["date"] >= a[329][0]:
                break
            for k in x:
                if k != "actual":
                    self.assertEqual(x[k], y[k], (x["date"], k))
            if x["date"] < a[328][0]:
                self.assertEqual(x["actual"], y["actual"])

    def test_split_is_by_date(self):
        s = ct._symbol_samples(("X", bars(500, 3), bars(500, 4), 1, 0))
        dev, hold, cut = ct.split(s)
        self.assertTrue(max(x["date"] for x in dev) < cut <= min(x["date"] for x in hold))

    def test_score_against_no_change(self):
        s = [{"actual": 2.0}, {"actual": -1.0}]
        r = ct.score(s, lambda x: 0.5)
        self.assertAlmostEqual(r["mae"], (1.5 + 1.5) / 2)
        self.assertAlmostEqual(r["vs_zero_pct"], 0.0)
        self.assertEqual(r["hit"], 0.5)

    def test_runs_end_to_end(self):
        hist = {f"S{i}": bars(420, 10 + i) for i in range(4)}
        hist["SPY"] = bars(420, 99)
        samples = ct.build_samples(hist, stride=3, workers=1)
        res = ct.run(samples, log=lambda m: None)
        self.assertIn("No change (baseline)", res["models"])
        self.assertIn("Holdout MAE", ct.report(res))


if __name__ == "__main__":
    unittest.main()
