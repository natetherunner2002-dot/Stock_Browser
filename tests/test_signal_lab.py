"""Signal lab: no lookahead, fill/cost arithmetic, headline parsing, search bookkeeping. No network."""
import math
import random
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from predictors import signal_search as SS  # noqa: E402
from predictors import signals as S  # noqa: E402
from predictors.signal_lab import Event, Market, Rules, random_twin, reaction_index, simulate  # noqa: E402


def fake_bars(n_stocks=30, days=420, seed=1):
    rng = random.Random(seed)
    d0 = date(2022, 1, 3)
    dates = []
    d = d0
    while len(dates) < days:
        if d.weekday() < 5:
            dates.append(d.isoformat())
        d += timedelta(days=1)
    bars = {}
    for k in range(n_stocks + 1):
        sym = "SPY" if k == 0 else f"S{k:02d}"
        px, rows = 100.0, []
        for day in dates:
            o = px * (1 + rng.gauss(0, 0.01) + (0.05 if rng.random() < 0.01 else 0))
            c = o * (1 + rng.gauss(0.0005, 0.015))
            h, l = max(o, c) * 1.005, min(o, c) * 0.995
            v = 1e6 * (4 if rng.random() < 0.03 else 1)
            rows.append([day, round(o, 4), round(h, 4), round(l, 4), round(c, 4), v])
            px = c
        bars[sym] = rows
    return bars


class TestLab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = fake_bars()
        cls.m = Market(cls.bars)

    def test_reaction_day(self):
        dates = ["2024-01-02", "2024-01-03", "2024-01-05"]
        self.assertEqual(reaction_index(dates, "2024-01-03", after_close=False), 1)
        self.assertEqual(reaction_index(dates, "2024-01-03", after_close=True), 2)
        self.assertEqual(reaction_index(dates, "2024-01-04", after_close=False), 2)  # holiday -> next session
        self.assertIsNone(reaction_index(dates, "2024-01-05", after_close=True))

    def test_signals_do_not_look_ahead(self):
        """Events decided on day t must be the same whether or not later days exist."""
        m = self.m
        cut = 350
        mt = m.truncated(cut)
        for fn in (lambda x: S.gap_go(x, min_gap=0.02, min_vratio=1.5, regime=None),
                   lambda x: S.reversal(x, regime=None),
                   lambda x: S.breakout(x, regime=None),
                   lambda x: SS.events_for(x, {"side": 1, "hold": 5, "when": [{"f": "r5", "op": "<=", "x": -0.05}]})):
            full = {(e.t, e.sym, e.side) for e in fn(m) if e.t <= cut}
            part = {(e.t, e.sym, e.side) for e in fn(mt)}
            self.assertEqual(full, part)

    def test_one_trade_arithmetic(self):
        m = self.m
        s, t = 0, 300
        rules = Rules(slots=1, hold=3, slippage_bp=10)
        trades = []
        res = simulate(m, [Event(t, s, +1, 1.0)], rules, 290, 320, capital=1000, trades_out=trades)
        self.assertEqual(len(trades), 1)
        entry = m.O[s, t + 1] * 1.001
        exit_ = m.C[s, t + 3] * 0.999
        expect = (exit_ / entry - 1) * 100 - exit_ / entry * 0.003
        self.assertAlmostEqual(trades[0]["net_pct"], expect, places=6)
        self.assertEqual(trades[0]["entry_day"], m.dates[t + 1])
        self.assertEqual(trades[0]["exit_day"], m.dates[t + 3])
        self.assertAlmostEqual(res.final_equity, 1000 * (1 + expect / 100), places=1)

    def test_signal_on_last_day_is_not_traded(self):
        res = simulate(self.m, [Event(320, 0, +1, 1.0)], Rules(slots=1, hold=3), 290, 320)
        self.assertEqual(res.trades, 0)

    def test_slots_and_no_leverage(self):
        evs = [Event(300, s, +1, float(s)) for s in range(10)]
        tr = []
        simulate(self.m, evs, Rules(slots=4, hold=2), 290, 320, trades_out=tr)
        self.assertEqual(len(tr), 4)
        self.assertEqual({x["sym"] for x in tr}, {self.m.syms[s] for s in (9, 8, 7, 6)})  # strongest first

    def test_random_twin_keeps_days_and_count(self):
        evs = [Event(300, 1, +1, 1.0), Event(300, 2, +1, 1.0), Event(310, 3, -1, 1.0)]
        tw = random_twin(self.m, evs, seed=3, min_dollars=0)
        self.assertEqual(sorted((e.t, e.side) for e in tw), sorted((e.t, e.side) for e in evs))

    def test_headlines(self):
        self.assertTrue(S.EPS_BEAT.search("Apple Q4 2025 Adj. EPS $1.64 Beats $1.60 Estimate, Sales $94.9B Beat $94.3B"))
        self.assertTrue(S.EPS_MISS.search("Nike Q2 EPS $0.78 Misses $0.85 Estimate, Sales $12.4B Beat $12.1B"))
        self.assertFalse(S.SALES_MISS.search("Nike Q2 EPS $0.78 Misses $0.85 Estimate, Sales $12.4B Beat $12.1B"))
        self.assertTrue(S.UPGRADE.search("Morgan Stanley Upgrades Nike to Overweight"))
        self.assertTrue(S.DOWNGRADE.search("Goldman Lowers Price Target on Tesla"))
        self.assertTrue(S.GUIDE_UP.search("Nike Raises FY26 Guidance"))
        self.assertFalse(S.GUIDE_UP.search("Nike shares rise after earnings"))

    def test_headline_after_close_counts_next_session(self):
        m = self.m
        day = m.dates[300]
        # 21:30 UTC in winter/summer is after the 4 PM ET close
        hits = S.news_days(m, [[f"{day}T21:30:00", "Firm Upgrades S01 to Buy", ["S01"]]], S.UPGRADE)
        self.assertEqual(list(hits), [(m.si["S01"], 301)])
        hits = S.news_days(m, [[f"{day}T14:00:00", "Firm Upgrades S01 to Buy", ["S01"]]], S.UPGRADE)
        self.assertEqual(list(hits), [(m.si["S01"], 300)])

    def test_needed_t_grows(self):
        self.assertGreaterEqual(SS.needed_t(10), 2.5)
        self.assertGreater(SS.needed_t(10000), SS.needed_t(100))
        self.assertAlmostEqual(SS.needed_t(10000), math.sqrt(2 * math.log(10000)))

    def test_search_counts_every_try(self):
        reg = {}
        SS.search(self.m, reg, n_new=8, seed=1, today=self.m.dates[-1], log=lambda *a: None)
        self.assertEqual(reg["tried"], len(reg["rules"]))
        n = reg["tried"]
        SS.search(self.m, reg, n_new=8, seed=2, today=self.m.dates[-1], log=lambda *a: None)
        self.assertGreater(reg["tried"], n)
        for r in reg["rules"].values():
            self.assertIn(r["status"], ("tried", "holdout_failed", "forward"))

    def test_own_trade_hypotheses_need_enough_trades(self):
        rng = random.Random(0)
        few = [{"net_pct": 1.0, "features": {"r5": -0.1}}] * 5
        self.assertEqual(SS.from_own_trades(few, rng), [])
        many = ([{"net_pct": 2.0, "features": {"r5": -0.12}}] * 8 + [{"net_pct": -2.0, "features": {"r5": 0.11}}] * 8)
        rules = SS.from_own_trades(many, rng)
        self.assertTrue(any(c["f"] == "r5" and c["op"] == "<=" for r in rules for c in r["when"]))



class TestWatch(unittest.TestCase):
    def test_watch_rules_are_forward_and_not_counted(self):
        reg = SS.add_watch({"tried": 3, "rules": {}})
        self.assertEqual(reg["tried"], 3)
        self.assertTrue(reg["rules"])
        for r in reg["rules"].values():
            self.assertEqual(r["status"], "forward")
        n = len(reg["rules"])
        SS.add_watch(reg)
        self.assertEqual(len(reg["rules"]), n)


if __name__ == "__main__":
    unittest.main()
