"""Backtest: no lookahead, fills/stops/costs arithmetic, lessons only from earlier trades. No network."""
import math
import random
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from predictors import backtest as bt  # noqa: E402


def bars(n, seed, start="2022-01-03", drift=0.03):
    rng = random.Random(seed)
    d, out, c = date.fromisoformat(start), [], 100.0
    while len(out) < n:
        if d.weekday() < 5:
            o = c * math.exp(rng.gauss(0, 0.6) / 100)
            c = o * math.exp(rng.gauss(drift, 1.5) / 100)
            hi, lo = max(o, c) * (1 + abs(rng.gauss(0, 0.5)) / 100), min(o, c) * (1 - abs(rng.gauss(0, 0.5)) / 100)
            out.append([d.isoformat(), round(o, 4), round(hi, 4), round(lo, 4), round(c, 4), 1_000_000])
        d += timedelta(days=1)
    return out


def universe(n_days=700, n=6):
    u = {f"S{i}": bars(n_days, 10 + i) for i in range(n)}
    u["SPY"] = bars(n_days, 99)
    return u


class BacktestTests(unittest.TestCase):
    def test_rows_have_no_lookahead(self):
        """Changing prices after day D must not change anything the decision on D reads."""
        u = universe(400, 1)
        cut = 330
        v = {s: b[:cut] + [[x[0]] + [p * 3 for p in x[1:5]] + [x[5]] for x in b[cut:]] for s, b in u.items()}
        ra = bt._symbol_rows(("S0", u["S0"], [b[0] for b in u["SPY"]], [b[4] for b in u["SPY"]]))
        rb = bt._symbol_rows(("S0", v["S0"], [b[0] for b in v["SPY"]], [b[4] for b in v["SPY"]]))
        last_decision = u["S0"][cut - 1][0]
        checked = 0
        for x, y in zip(ra, rb):
            if x["date"] > last_decision:
                break
            for k in x:
                if k in ("next", "actual") and x["date"] == last_decision:
                    continue   # the next session is the changed one: only read at execution
                self.assertEqual(x[k], y[k], (x["date"], k))
            checked += 1
        self.assertGreater(checked, 50)

    def test_training_never_sees_the_quarter_it_trades(self):
        u = universe(700, 5)
        rows = bt.build_rows(u, workers=1)
        res = bt.run(rows, u["SPY"], bt.Settings(min_dollar_volume=0), log=lambda m: None)
        for start, m in res["models"].items():
            self.assertLess(m["to"], start)

    def test_buy_fill_stop_and_costs(self):
        s = bt.Settings(slippage_bps=10, sell_fee_pct=0.0)
        net, kind = bt.execute("BUY", {"open": 100, "high": 103, "low": 99, "close": 102}, s)
        self.assertEqual(kind, "close")
        self.assertAlmostEqual(net, (102 * 0.999 / (100 * 1.001) - 1) * 100)
        net, kind = bt.execute("BUY", {"open": 100, "high": 101, "low": 90, "close": 99}, s)
        self.assertEqual(kind, "stop")
        self.assertAlmostEqual(net, (100.1 * 0.95 * 0.999 / 100.1 - 1) * 100)
        self.assertLess(net, -5)

    def test_short_fill_and_stop(self):
        s = bt.Settings(slippage_bps=0, sell_fee_pct=0.0)
        net, kind = bt.execute("SELL", {"open": 100, "high": 101, "low": 95, "close": 96}, s)
        self.assertEqual(kind, "close")
        self.assertAlmostEqual(net, 4.0)
        net, kind = bt.execute("SELL", {"open": 100, "high": 110, "low": 99, "close": 108}, s)
        self.assertEqual(kind, "stop")
        self.assertAlmostEqual(net, -5.0)

    def test_lessons_need_both_halves_losing(self):
        ctx = {"side": "SELL", "gap_with_pct": 0, "vol_pct": 1, "move5_with_pct": 0, "spy_r1_pct": 0, "z": 0.2}
        losing = [{"net_pct": -0.5 + 0.1 * (i % 3), "context": ctx} for i in range(40)]
        self.assertIn("short", bt.learn_lessons(losing))
        mixed = [{"net_pct": -1.0 if i < 20 else 0.5, "context": ctx} for i in range(40)]
        self.assertNotIn("short", bt.learn_lessons(mixed))

    def test_end_to_end_and_bar(self):
        u = universe(700, 6)
        rows = bt.build_rows(u, workers=1)
        s = bt.Settings(min_dollar_volume=0, learn=True)
        res = bt.run(rows, u["SPY"], s, log=lambda m: None)
        sm = bt.summarize(res, s)
        self.assertGreater(sm["trades"], 0)
        self.assertEqual(len(sm["bar"]["checks"]), 3)
        for t in res["trades"]:
            self.assertGreater(t["exit_date"], t["decided"])
        # lessons used in a quarter come only from trades closed before it
        for q, keys in res["lessons_by_quarter"].items():
            self.assertEqual(keys, sorted(bt.learn_lessons([t for t in res["trades"] if t["exit_date"] < q])))


    def test_backtest_lessons_reach_patrick_only(self):
        import json
        import tempfile
        from predictors import lessons
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"agents": {"Patrick": ["Stats calls alone lost money."], "Matthew": ["x"]}}, f)
        self.assertIn("Stats calls alone lost money.", lessons.backtest_block("Patrick", f.name))
        self.assertEqual(lessons.backtest_block("Matthew", f.name), "")
        self.assertEqual(lessons.backtest_block("Patrick", f.name + ".missing"), "")
        self.assertIn("Patrick:", lessons.backtest_note(f.name)["text"])


if __name__ == "__main__":
    unittest.main()
