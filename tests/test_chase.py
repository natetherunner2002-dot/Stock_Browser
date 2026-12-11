import unittest

from predictors import chase

CSV = """filer_name,chamber,party,state,transaction_date,filing_date,disclosure_delay_days,is_late_filing,ticker,asset_name,security_type,transaction_type,amount_range,amount_min_usd,amount_max_usd,filing_url
A,house,R,FL,2026-11-01,2026-11-20,19,No,MSFT,Microsoft,stock,Purchase,"$1,001 - $15,000",1001,15000,https://x/1.pdf
B,house,D,CA,2026-11-02,2026-11-30,28,No,MSFT,Microsoft,stock,Purchase,"$1,001 - $15,000",1001,15000,https://x/2.pdf
A,house,R,FL,2026-11-03,2026-11-25,22,No,NVDA,Nvidia,stock,Purchase,"$1,001 - $15,000",1001,15000,https://x/3.pdf
A,house,R,FL,2026-11-04,2026-11-26,22,No,NVDA,Nvidia,stock,Purchase,"$1,001 - $15,000",1001,15000,https://x/4.pdf
C,senate,D,NY,2026-09-01,2026-10-01,30,No,AAPL,Apple,stock,Purchase,"$1,001 - $15,000",1001,15000,https://x/5.pdf
D,senate,D,NY,2026-11-01,2026-11-28,27,No,AAPL,Apple,stock,Purchase,"$1,001 - $15,000",1001,15000,https://x/6.pdf
E,house,R,TX,2026-11-01,2026-11-29,28,No,MSFT,Microsoft,stock,Sale (Full),"$1,001 - $15,000",1001,15000,https://x/7.pdf
"""


class Chase(unittest.TestCase):
    def test_cluster_needs_a_different_member_in_the_30_days_before(self):
        sig = chase.cluster_signals(chase.purchases(CSV))
        self.assertEqual([(s["sym"], s["who"]) for s in sig], [("MSFT", "B")])  # A's MSFT came first; NVDA same member; AAPL 58 days apart
        self.assertEqual(sig[0]["with"], ["A"])


if __name__ == "__main__":
    unittest.main()
