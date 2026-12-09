import unittest

import numpy as np

from predictors.vwap_ema import indicators, portfolio, run_rule


def day_bars(prices, day=1):
    n = len(prices)
    c = np.array(prices, float)
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + 0.01
    l = np.minimum(o, c) - 0.01
    v = np.full(n, 1000.0)
    d = np.full(n, day, np.int64)
    bar = np.arange(n, dtype=np.int64)
    last = np.zeros(n, np.int64)
    last[-1] = 1
    return d, bar, last, o, h, l, c, v


class VwapEma(unittest.TestCase):
    def test_vwap_resets_each_day(self):
        d = np.array([1, 1, 2], np.int64)
        c = np.array([10.0, 20.0, 30.0])
        vwap, ema = indicators(d, c, c, c, c, np.ones(3))
        self.assertAlmostEqual(vwap[1], 15.0)
        self.assertAlmostEqual(vwap[2], 30.0)
        self.assertAlmostEqual(ema[1], 10 + 0.2 * 10)

    def test_cross_long_fills_next_open_and_flat_at_close(self):
        prices = [100] * 6 + [99, 98, 97, 98, 100, 102, 104, 106, 108, 110]
        d, bar, last, o, h, l, c, v = day_bars(prices)
        vwap, ema = indicators(d, o, h, l, c, v)
        ei, xi, dr, rt = run_rule(d, bar, last, o, h, l, c, ema, vwap, 0, 0, 0, 0, 120, 3, 0.0, np.zeros(len(c), np.int64))
        self.assertGreaterEqual(len(ei), 1)
        a = ei[-1]
        self.assertEqual(dr[-1], 1)
        self.assertTrue(ema[a - 1] > vwap[a - 1] and ema[a - 2] <= vwap[a - 2])  # signal on the bar before
        self.assertEqual(xi[-1], len(prices) - 1)                               # sold at the close
        self.assertAlmostEqual(rt[-1], (c[-1] - o[a]) / o[a])

    def test_no_entry_after_cutoff_and_slippage(self):
        prices = [100] * 6 + [99, 98, 97, 98, 100, 102, 104, 106, 108, 110]
        d, bar, last, o, h, l, c, v = day_bars(prices)
        vwap, ema = indicators(d, o, h, l, c, v)
        self.assertEqual(len(run_rule(d, bar, last, o, h, l, c, ema, vwap, 0, 0, 0, 0, 5, 3, 0.0, np.zeros(len(c), np.int64))[0]), 0)
        r0 = run_rule(d, bar, last, o, h, l, c, ema, vwap, 0, 0, 0, 0, 120, 3, 0.0, np.zeros(len(c), np.int64))[3]
        r1 = run_rule(d, bar, last, o, h, l, c, ema, vwap, 0, 0, 0, 0, 120, 3, 0.001, np.zeros(len(c), np.int64))[3]
        self.assertAlmostEqual(r0[-1] - r1[-1], 0.002)

    def test_portfolio_slots_and_pdt(self):
        trades = [(1, 1010, 1020, 0.01), (1, 1011, 1015, 0.01), (1, 1012, 1013, 0.01)]
        eq, dd, n, _, _ = portfolio(trades, [1], 1, 1, slots=2)
        self.assertEqual(n, 2)
        self.assertAlmostEqual(eq, 10_000 * 1.01)
        many = [(d, d * 1000 + 10, d * 1000 + 20, 0.01) for d in range(1, 11)]
        self.assertEqual(portfolio(many, list(range(1, 11)), 1, 10, slots=1, pdt=True)[2], 6)


if __name__ == "__main__":
    unittest.main()
