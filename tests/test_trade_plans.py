"""Wait answers and entry/exit plans: no lookahead, fills, and agreement with the signal lab. No network."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from predictors import signals as S  # noqa: E402
from predictors import trade_plans as P  # noqa: E402
from predictors.signal_lab import Event, Market, Rules, simulate  # noqa: E402
from tests.test_signal_lab import fake_bars  # noqa: E402


class TestTradePlans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = Market(fake_bars())
        cls.ev = S.gap_go(cls.m, min_gap=0.02, min_vratio=1.5, regime=None)

    def test_market_plan_matches_lab(self):
        """A market entry with a % stop and no target is the lab's own trade."""
        m, ev = self.m, self.ev
        a = simulate(m, ev, Rules(slots=5, hold=10, stop_pct=15.0), 260, len(m.dates) - 1)
        b = P.simulate_plans(m, P.planned(m, ev, entry="market", stop="pct15", target="none"),
                             Rules(slots=5, hold=10), 260, len(m.dates) - 1)
        self.assertEqual(a.trades, b.trades)
        self.assertAlmostEqual(a.final_equity, b.final_equity, delta=a.final_equity * 1e-3)

    def test_plans_and_waits_do_not_look_ahead(self):
        m, cut = self.m, 380
        mt = m.truncated(cut)
        for kw in (dict(entry="limit_half_atr", stop="day_low", target="r2"),
                   dict(entry="limit_gapfill", stop="atr2", target="hi52")):
            full = {(e.t, e.sym): e.info["plan"] for e in P.planned(m, self.ev, **kw) if e.t <= cut}
            part = {(e.t, e.sym): e.info["plan"] for e in P.planned(mt, S.gap_go(mt, min_gap=0.02, min_vratio=1.5, regime=None), **kw)}
            self.assertEqual(full.keys(), part.keys())
            for k in full:
                for f in ("limit", "stop", "target"):
                    x, y = full[k][f], part[k][f]
                    self.assertTrue((x is None and y is None) or np.isclose(x, y), (k, f, x, y))
        w_full = {(e.t, e.sym) for e in P.wait_events(m, self.ev, "close_up", 2) if e.t <= cut}
        w_part = {(e.t, e.sym) for e in P.wait_events(mt, [e for e in self.ev if e.t <= cut], "close_up", 2)}
        self.assertEqual(w_full, w_part)

    def test_wait_buys_only_after_confirmation(self):
        m = self.m
        for e in P.wait_events(m, self.ev, "above_high", 2):
            t0 = e.t - e.info["waited"]
            self.assertGreater(m.C[e.sym, e.t], m.H[e.sym, t0])
            self.assertIn(e.info["waited"], (1, 2))

    def test_limit_fill_and_expiry(self):
        """A limit far below the market never fills; one at the open fills at the open."""
        m = self.m
        t, s = 300, 3
        far = Event(t, s, 1, 1.0, {"plan": {"limit": m.C[s, t] * 0.5, "valid": 2, "stop": None, "target": None}})
        r = P.simulate_plans(m, [far], Rules(slots=1, hold=5), t, t + 10)
        self.assertEqual(r.trades, 0)
        at = Event(t, s, 1, 1.0, {"plan": {"limit": m.O[s, t + 1] * 1.01, "valid": 1, "stop": None, "target": None}})
        trades = []
        P.simulate_plans(m, [at], Rules(slots=1, hold=1), t, t + 10, trades_out=trades)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["entry_day"], m.dates[t + 1])


if __name__ == "__main__":
    unittest.main()
