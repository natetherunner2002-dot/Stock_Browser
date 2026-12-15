import unittest

import numpy as np

from predictors import regimes as R


class RegimeTests(unittest.TestCase):
    def test_calm_bull_and_crash(self):
        up = list(100 * np.exp(np.linspace(0, 0.3, 300)))
        self.assertEqual(R.label_series(up)[-1], "bull_calm")
        crash = up + [up[-1] * (0.97 ** k) for k in range(1, 6)]
        self.assertEqual(R.label_series(crash)[-1], "crash")

    def test_no_lookahead(self):
        rng = np.random.default_rng(1)
        c = list(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 400))))
        full = R.label_series(c)
        for t in (250, 320, 399):
            self.assertEqual(R.label_series(c[:t + 1])[-1], full[t])

    def test_note(self):
        pb = {"by_regime": {"bear": {"momentum": {"n": 50, "avg_pct": 2.0, "excess_pct": 1.0, "win_pct": 60}}}}
        note = R.playbook_note("bear", pb)
        self.assertIn("bear market", note)
        self.assertIn("momentum", note)
        self.assertEqual(R.playbook_note(None, pb), "")


class SetupSkipTests(unittest.TestCase):
    def test_skip_table(self):
        self.assertFalse(R.setup_allowed("breakout", "bear"))
        self.assertTrue(R.setup_allowed("breakout", "bull_calm"))
        self.assertFalse(R.setup_allowed("gap_and_go", "crash"))
        self.assertTrue(R.setup_allowed("gap_and_go", "bear"))


if __name__ == "__main__":
    unittest.main()
