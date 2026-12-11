import unittest

from predictors.bar_fixes import clean_bars


class BarFixes(unittest.TestCase):
    def test_share_change_and_bad_bar(self):
        bars = {"AZN": [["2026-01-30", 91, 92, 90, 91.2, 1000], ["2026-02-02", 184, 189, 183, 185, 500]],
                "IP": [["2026-12-03", 40, 41, 39, 40, 10], ["2026-12-04", 40, 41, -43, -42.7, 10]],
                "MSFT": [["2026-01-30", 1, 1, 1, 1, 1]]}
        fixed, notes = clean_bars(bars)
        self.assertEqual(fixed["AZN"][0][4], 182.4)
        self.assertEqual(fixed["AZN"][0][5], 500)
        self.assertEqual(fixed["AZN"][1][4], 185)
        self.assertEqual(len(fixed["IP"]), 1)
        self.assertEqual(fixed["MSFT"], bars["MSFT"])
        self.assertEqual(len(notes), 2)
        self.assertEqual(bars["AZN"][0][4], 91.2)  # input untouched


if __name__ == "__main__":
    unittest.main()
