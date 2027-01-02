# Signal search

Through 2026-12-07: 883 rules tried so far; a new rule now needs a tuning-years excess t-stat of 3.7 to be checked on the holdout.
Own proposals used for ideas: 10.

**Ready (passed forward days too): 0**

**Being checked on new days: 2**
- buy when opening gap vs yesterday's close >= 0.04 and 12-month return skipping the last month >= 0 and volume vs 20-day average >= 3; hold 10 days (found 2026-12-07, combo study 2026-12-08: gap-and-go + 12-month momentum above 0; tuning excess t +0.0)
- buy when opening gap vs yesterday's close >= 0.04 and volume vs 20-day average >= 3; hold 10 days (found 2026-12-07, signal lab 2026-12-08: gap-and-go; tuning excess t +0.0)

**Looked good, failed the holdout: 3**
- buy when opening gap vs yesterday's close <= -0.06 and 21-day return <= -0.08; hold 10 days (found 2026-12-07, search; tuning excess t +3.1)
- buy when opening gap vs yesterday's close >= 0.06 and where the close sits in the day's range (0 low, 1 high) >= 0.5; hold 10 days (found 2026-12-07, search; tuning excess t +3.7)
- buy when opening gap vs yesterday's close <= -0.06 and 12-month return skipping the last month >= 0.6; hold 10 days (found 2026-12-07, search; tuning excess t +3.7)

**Retired: 0**

Closest misses: short when today's move vs the market, in volatilities >= 1 and SPY vs its 200-day average <= -0.03; hold 10 days (t +3.7); buy when opening gap vs yesterday's close >= 0.04 and SPY vs its 200-day average >= 0.03; hold 20 days (t +3.7); buy when 5-day return <= -0.05 and close vs 50-day average >= 0.03; hold 10 days (t +3.4)
