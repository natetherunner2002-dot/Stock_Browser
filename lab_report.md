# Signal lab

Bars 2021-10-04..2026-12-07, 514 stocks (today's S&P 500 + Nasdaq-100). Headlines 2026-04-29..2026-12-08 (70,399).

**The bar:** beat SPY after all costs, 50+ trades, drawdown under 10%, on the tuning years AND the holdout, and beat 90% of random twins (same days, random stocks) in both. $12,000, 5 bp slippage a side, fees.

| Signal | Window | Trades | Avg trade | vs avg stock | $12k became | SPY | Drawdown | Beat twins | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| gap-and-go (any big gap held on heavy volume) | tuning 2022-10-14..2025-04-10 | 426 | +2.11% | +1.12% (t +2.7) | $18,513 | $17,687 | 8.2% | 100% | ok |
|  | holdout 2025-04-11..2026-12-07 | 293 | +1.33% | +0.95% (t +1.7) | $14,461 | $16,813 | 6.7% | 100% | fail: did not beat SPY |
| gap-and-go + 12-month momentum above 0 (combo study 2026-12-08) | tuning 2022-10-14..2025-04-10 | 231 | +2.72% | +1.71% (t +2.7) | $21,787 | $17,687 | 9.3% | 100% | ok |
|  | holdout 2025-04-11..2026-12-07 | 158 | +1.64% | +1.15% (t +1.6) | $15,363 | $16,813 | 10.5% | 100% | fail: did not beat SPY; drawdown 10.5% (limit 10%) |
| short-term reversal (5-day losers) | tuning 2022-10-14..2025-04-10 | 1250 | +0.37% | +0.05% (t +0.4) | $18,166 | $17,687 | 22.5% | 100% | drawdown 22.5% (limit 10%) |
|  | holdout 2025-04-11..2026-12-07 | 840 | +0.49% | +0.03% (t +0.2) | $17,205 | $16,813 | 18.7% | 85% | fail: drawdown 18.7% (limit 10%) |
| 12-1 momentum (monthly top 10) | tuning 2022-10-14..2025-04-10 | 260 | +5.33% | +3.88% (t +3.4) | $40,028 | $17,687 | 35.1% | 100% | drawdown 35.1% (limit 10%) |
|  | holdout 2025-04-11..2026-12-07 | 170 | +2.13% | +1.18% (t +0.7) | $13,870 | $16,813 | 58.9% | 45% | fail: did not beat SPY; drawdown 58.9% (limit 10%) |
| 52-week-high breakout | tuning 2022-10-14..2025-04-10 | 275 | +0.99% | -0.07% (t -0.1) | $14,943 | $17,687 | 23.5% | 45% | did not beat SPY; drawdown 23.5% (limit 10%) |
|  | holdout 2025-04-11..2026-12-07 | 183 | +3.94% | +2.52% (t +2.1) | $23,614 | $16,813 | 15.4% | 100% | fail: drawdown 15.4% (limit 10%) |
| earnings beat (EPS + sales) and the stock agreed | tuning 2026-04-29..2026-09-09 | 53 | +2.40% | -0.04% (t -0.0) | $12,755 | $12,894 | 4.2% | 50% | did not beat SPY |
|  | holdout 2026-09-10..2026-12-07 | 28 | -2.11% | -1.69% (t -1.2) | $11,663 | $11,439 | 6.9% | 25% | fail: only 28 trades (need 50) |
| earnings miss (EPS + sales), short | tuning 2026-04-29..2026-09-09 | 7 | +0.45% | +2.24% (t +0.8) | $12,018 | $12,894 | 1.1% | 80% | only 7 trades (need 50); did not beat SPY |
|  | holdout 2026-09-10..2026-12-07 | 1 | +10.49% | +6.64% (t +0.0) | $12,063 | $11,439 | 0.3% | 80% | fail: only 1 trades (need 50) |
| post-earnings drift (big move vs market, both sides) | tuning 2026-04-29..2026-09-09 | 88 | +0.46% | -0.05% (t -0.1) | $12,201 | $12,894 | 5.7% | 50% | did not beat SPY |
|  | holdout 2026-09-10..2026-12-07 | 55 | +0.22% | +0.53% (t +0.5) | $12,087 | $11,439 | 3.1% | 50% | fail: tuning years or twins |
| earnings gap continuation | tuning 2026-04-29..2026-09-09 | 70 | +0.23% | -0.66% (t -0.8) | $12,090 | $12,894 | 5.1% | 35% | did not beat SPY |
|  | holdout 2026-09-10..2026-12-07 | 31 | -0.90% | -0.53% (t -0.5) | $11,860 | $11,439 | 3.8% | 35% | fail: only 31 trades (need 50) |
| analyst upgrade, stock agreed | tuning 2026-04-29..2026-09-09 | 183 | +0.94% | +0.13% (t +0.2) | $12,932 | $12,894 | 10.5% | 55% | drawdown 10.5% (limit 10%) |
|  | holdout 2026-09-10..2026-12-07 | 127 | -0.37% | -0.74% (t -1.2) | $11,727 | $11,439 | 11.3% | 15% | fail: drawdown 11.3% (limit 10%) |
| analyst downgrade, stock agreed (short) | tuning 2026-04-29..2026-09-09 | 168 | -1.28% | -0.72% (t -1.3) | $10,756 | $12,894 | 12.5% | 20% | did not beat SPY; drawdown 12.5% (limit 10%) |
|  | holdout 2026-09-10..2026-12-07 | 120 | -2.73% | -2.68% (t -3.3) | $10,162 | $11,439 | 16.1% | 0% | fail: did not beat SPY; drawdown 16.1% (limit 10%) |
| guidance raised, stock agreed | tuning 2026-04-29..2026-09-09 | 60 | +0.39% | -1.99% (t -1.7) | $12,133 | $12,894 | 3.8% | 10% | did not beat SPY |
|  | holdout 2026-09-10..2026-12-07 | 31 | -1.43% | -0.96% (t -0.5) | $11,733 | $11,439 | 6.0% | 25% | fail: only 31 trades (need 50) |
| guidance cut, stock agreed (short) | tuning 2026-04-29..2026-09-09 | 16 | +0.66% | +1.40% (t +0.9) | $12,062 | $12,894 | 1.8% | 85% | only 16 trades (need 50); did not beat SPY |
|  | holdout 2026-09-10..2026-12-07 | 4 | +2.29% | +0.59% (t +0.2) | $12,054 | $11,439 | 0.7% | 70% | fail: only 4 trades (need 50) |

Caveats: the stock list is today's index members, which flatters buying (the random twins and the 'vs avg stock' column correct for most of that); shorts assume free borrowing; headline-based signals only have the years the headlines cover.
