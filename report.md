# Chase: does buying what company insiders buy beat SPY?
Source: openinsider (2021-07..2026-12). 4307 open-market purchase filings in our 514-stock list (406 stocks, 1305 insiders). Median delay trade -> filing: 2 days.
Tuning 2022-10-14..2025-04-10, holdout 2025-04-11..2026-12-07. Dropped for broken price history: ECHO, MRNA.
Rule to pass: tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.

## all insider buys (1485 tuning / 1098 holdout signals)
1 week    tuning   $13,168 vs SPY $17,687, DD 10.3%, 910 trades, twins 25% | per pick vs avg stock +0.17% (t +0.5), vs SPY +0.17% -> fail: did not beat SPY; drawdown 10.3% (limit 10%)
1 week    holdout  $12,766 vs SPY $16,813, DD 13.9%, 680 trades, twins 30% | per pick vs avg stock -0.51% (t -1.2), vs SPY -0.50% -> fail: did not beat SPY; drawdown 13.9% (limit 10%)
1 month   tuning   $15,874 vs SPY $17,687, DD 18.9%, 504 trades, twins 35% | per pick vs avg stock +1.52% (t +0.8), vs SPY +1.53% -> fail: did not beat SPY; drawdown 18.9% (limit 10%)
1 month   holdout  $14,936 vs SPY $16,813, DD 11.7%, 332 trades, twins 20% | per pick vs avg stock -1.76% (t -0.9), vs SPY -1.72% -> fail: did not beat SPY; drawdown 11.7% (limit 10%)
3 months  tuning   $18,511 vs SPY $17,687, DD 18.7%, 200 trades, twins 90% | per pick vs avg stock +5.39% (t +0.8), vs SPY +5.19% -> fail: drawdown 18.7% (limit 10%)
3 months  holdout  $16,392 vs SPY $16,813, DD 14.6%, 140 trades, twins 20% | per pick vs avg stock -4.20% (t -0.6), vs SPY -3.94% -> fail: did not beat SPY; drawdown 14.6% (limit 10%)

## buys $100k+ (632 tuning / 539 holdout signals)
1 week    tuning   $12,916 vs SPY $17,687, DD 5.7%, 550 trades, twins 70% | per pick vs avg stock +0.15% (t +0.3), vs SPY +0.12% -> fail: did not beat SPY
1 week    holdout  $13,126 vs SPY $16,813, DD 7.6%, 436 trades, twins 70% | per pick vs avg stock +0.13% (t +0.3), vs SPY +0.17% -> fail: did not beat SPY
1 month   tuning   $14,789 vs SPY $17,687, DD 16.3%, 399 trades, twins 25% | per pick vs avg stock +0.36% (t +0.2), vs SPY +0.27% -> fail: did not beat SPY; drawdown 16.3% (limit 10%)
1 month   holdout  $15,065 vs SPY $16,813, DD 10.7%, 276 trades, twins 40% | per pick vs avg stock +0.32% (t +0.2), vs SPY +0.47% -> fail: did not beat SPY; drawdown 10.7% (limit 10%)
3 months  tuning   $17,634 vs SPY $17,687, DD 15.6%, 197 trades, twins 65% | per pick vs avg stock +2.06% (t +0.3), vs SPY +1.92% -> fail: did not beat SPY; drawdown 15.5% (limit 10%)
3 months  holdout  $16,141 vs SPY $16,813, DD 8.6%, 140 trades, twins 40% | per pick vs avg stock -0.14% (t -0.0), vs SPY +0.43% -> fail: did not beat SPY

## buys $1M+ (181 tuning / 214 holdout signals)
1 week    tuning   $12,576 vs SPY $17,687, DD 2.7%, 163 trades, twins 70% | per pick vs avg stock +0.27% (t +0.4), vs SPY +0.19% -> fail: did not beat SPY
1 week    holdout  $12,814 vs SPY $16,813, DD 3.4%, 166 trades, twins 95% | per pick vs avg stock +0.41% (t +0.5), vs SPY +0.58% -> fail: did not beat SPY
1 month   tuning   $13,164 vs SPY $17,687, DD 7.4%, 148 trades, twins 35% | per pick vs avg stock +0.03% (t +0.0), vs SPY +0.01% -> fail: did not beat SPY
1 month   holdout  $13,724 vs SPY $16,813, DD 10.2%, 146 trades, twins 85% | per pick vs avg stock +1.13% (t +0.3), vs SPY +1.56% -> fail: did not beat SPY; drawdown 10.2% (limit 10%)
3 months  tuning   $14,201 vs SPY $17,687, DD 16.2%, 134 trades, twins 20% | per pick vs avg stock +0.67% (t +0.1), vs SPY +0.57% -> fail: did not beat SPY; drawdown 16.2% (limit 10%)
3 months  holdout  $15,939 vs SPY $16,813, DD 12.4%, 116 trades, twins 45% | per pick vs avg stock -0.59% (t -0.0), vs SPY -0.05% -> fail: did not beat SPY; drawdown 12.4% (limit 10%)

## CEO/CFO buys (236 tuning / 148 holdout signals)
1 week    tuning   $12,551 vs SPY $17,687, DD 2.2%, 185 trades, twins 50% | per pick vs avg stock +0.04% (t +0.1), vs SPY +0.00% -> fail: did not beat SPY
1 week    holdout  $11,963 vs SPY $16,813, DD 4.9%, 127 trades, twins 55% | per pick vs avg stock -0.11% (t -0.1), vs SPY -0.03% -> fail: did not beat SPY
1 month   tuning   $13,297 vs SPY $17,687, DD 6.6%, 152 trades, twins 0% | per pick vs avg stock -0.49% (t -0.2), vs SPY -0.57% -> fail: did not beat SPY
1 month   holdout  $12,165 vs SPY $16,813, DD 8.2%, 119 trades, twins 0% | per pick vs avg stock -1.28% (t -0.4), vs SPY -1.20% -> fail: did not beat SPY
3 months  tuning   $14,542 vs SPY $17,687, DD 15.7%, 131 trades, twins 5% | per pick vs avg stock -0.14% (t -0.0), vs SPY -0.79% -> fail: did not beat SPY; drawdown 15.7% (limit 10%)
3 months  holdout  $14,568 vs SPY $16,813, DD 10.0%, 100 trades, twins 35% | per pick vs avg stock -0.86% (t -0.1), vs SPY -0.46% -> fail: did not beat SPY

## CEO/CFO buys $100k+ (146 tuning / 134 holdout signals)
1 week    tuning   $12,490 vs SPY $17,687, DD 1.7%, 131 trades, twins 90% | per pick vs avg stock +0.24% (t +0.4), vs SPY +0.18% -> fail: did not beat SPY
1 week    holdout  $11,929 vs SPY $16,813, DD 4.2%, 115 trades, twins 55% | per pick vs avg stock -0.22% (t -0.2), vs SPY -0.17% -> fail: did not beat SPY
1 month   tuning   $12,791 vs SPY $17,687, DD 7.0%, 121 trades, twins 30% | per pick vs avg stock -0.65% (t -0.2), vs SPY -0.71% -> fail: did not beat SPY
1 month   holdout  $12,385 vs SPY $16,813, DD 6.6%, 109 trades, twins 20% | per pick vs avg stock -1.02% (t -0.3), vs SPY -1.05% -> fail: did not beat SPY
3 months  tuning   $13,935 vs SPY $17,687, DD 14.5%, 114 trades, twins 60% | per pick vs avg stock -0.81% (t -0.1), vs SPY -1.46% -> fail: did not beat SPY; drawdown 14.5% (limit 10%)
3 months  holdout  $14,104 vs SPY $16,813, DD 9.8%, 90 trades, twins 20% | per pick vs avg stock -0.04% (t -0.0), vs SPY +0.36% -> fail: did not beat SPY

## any officer buys (329 tuning / 216 holdout signals)
1 week    tuning   $12,566 vs SPY $17,687, DD 2.8%, 259 trades, twins 65% | per pick vs avg stock -0.07% (t -0.1), vs SPY -0.13% -> fail: did not beat SPY
1 week    holdout  $12,108 vs SPY $16,813, DD 7.3%, 187 trades, twins 70% | per pick vs avg stock -0.26% (t -0.3), vs SPY -0.23% -> fail: did not beat SPY
1 month   tuning   $13,193 vs SPY $17,687, DD 9.3%, 214 trades, twins 20% | per pick vs avg stock -0.98% (t -0.4), vs SPY -1.06% -> fail: did not beat SPY
1 month   holdout  $13,156 vs SPY $16,813, DD 9.5%, 170 trades, twins 40% | per pick vs avg stock -1.37% (t -0.5), vs SPY -1.31% -> fail: did not beat SPY
3 months  tuning   $16,516 vs SPY $17,687, DD 17.9%, 165 trades, twins 70% | per pick vs avg stock -0.43% (t -0.1), vs SPY -0.94% -> fail: did not beat SPY; drawdown 17.9% (limit 10%)
3 months  holdout  $15,609 vs SPY $16,813, DD 9.1%, 121 trades, twins 40% | per pick vs avg stock -0.91% (t -0.1), vs SPY -0.78% -> fail: did not beat SPY

## director-only buys (923 tuning / 537 holdout signals)
1 week    tuning   $12,413 vs SPY $17,687, DD 7.4%, 607 trades, twins 5% | per pick vs avg stock +0.37% (t +0.8), vs SPY +0.37% -> fail: did not beat SPY
1 week    holdout  $12,577 vs SPY $16,813, DD 7.7%, 438 trades, twins 25% | per pick vs avg stock -0.52% (t -0.9), vs SPY -0.43% -> fail: did not beat SPY
1 month   tuning   $15,437 vs SPY $17,687, DD 22.1%, 437 trades, twins 35% | per pick vs avg stock +2.53% (t +1.0), vs SPY +2.58% -> fail: did not beat SPY; drawdown 22.1% (limit 10%)
1 month   holdout  $14,271 vs SPY $16,813, DD 11.1%, 286 trades, twins 10% | per pick vs avg stock -2.21% (t -0.9), vs SPY -2.11% -> fail: did not beat SPY; drawdown 11.1% (limit 10%)
3 months  tuning   $19,940 vs SPY $17,687, DD 19.1%, 199 trades, twins 85% | per pick vs avg stock +5.65% (t +0.7), vs SPY +5.33% -> fail: drawdown 19.1% (limit 10%)
3 months  holdout  $16,759 vs SPY $16,813, DD 9.0%, 139 trades, twins 45% | per pick vs avg stock -6.15% (t -0.7), vs SPY -5.81% -> fail: did not beat SPY

## no 10% owners (funds) (1231 tuning / 730 holdout signals)
1 week    tuning   $12,915 vs SPY $17,687, DD 8.7%, 835 trades, twins 35% | per pick vs avg stock +0.27% (t +0.8), vs SPY +0.26% -> fail: did not beat SPY
1 week    holdout  $12,898 vs SPY $16,813, DD 11.3%, 593 trades, twins 10% | per pick vs avg stock -0.40% (t -0.8), vs SPY -0.35% -> fail: did not beat SPY; drawdown 11.3% (limit 10%)
1 month   tuning   $15,399 vs SPY $17,687, DD 21.9%, 492 trades, twins 35% | per pick vs avg stock +2.03% (t +1.0), vs SPY +2.03% -> fail: did not beat SPY; drawdown 21.9% (limit 10%)
1 month   holdout  $14,325 vs SPY $16,813, DD 12.3%, 323 trades, twins 15% | per pick vs avg stock -1.90% (t -0.9), vs SPY -1.83% -> fail: did not beat SPY; drawdown 12.4% (limit 10%)
3 months  tuning   $18,340 vs SPY $17,687, DD 19.6%, 200 trades, twins 85% | per pick vs avg stock +4.66% (t +0.8), vs SPY +4.37% -> fail: drawdown 19.6% (limit 10%)
3 months  holdout  $15,849 vs SPY $16,813, DD 14.9%, 140 trades, twins 25% | per pick vs avg stock -4.63% (t -0.6), vs SPY -4.25% -> fail: did not beat SPY; drawdown 14.9% (limit 10%)

## 2+ insiders within 30 days (490 tuning / 295 holdout signals)
1 week    tuning   $12,269 vs SPY $17,687, DD 5.5%, 243 trades, twins 40% | per pick vs avg stock -0.27% (t -0.4), vs SPY -0.32% -> fail: did not beat SPY
1 week    holdout  $12,440 vs SPY $16,813, DD 2.8%, 171 trades, twins 90% | per pick vs avg stock -0.04% (t -0.1), vs SPY -0.05% -> fail: did not beat SPY
1 month   tuning   $12,767 vs SPY $17,687, DD 8.7%, 166 trades, twins 25% | per pick vs avg stock +0.84% (t +0.3), vs SPY +0.52% -> fail: did not beat SPY
1 month   holdout  $12,655 vs SPY $16,813, DD 8.6%, 129 trades, twins 10% | per pick vs avg stock -3.67% (t -1.3), vs SPY -3.64% -> fail: did not beat SPY
3 months  tuning   $15,475 vs SPY $17,687, DD 15.1%, 134 trades, twins 70% | per pick vs avg stock +8.85% (t +0.8), vs SPY +8.58% -> fail: did not beat SPY; drawdown 15.1% (limit 10%)
3 months  holdout  $13,539 vs SPY $16,813, DD 11.9%, 106 trades, twins 5% | per pick vs avg stock -7.92% (t -0.9), vs SPY -8.34% -> fail: did not beat SPY; drawdown 11.9% (limit 10%)

## 3+ insiders within 30 days (195 tuning / 98 holdout signals)
1 week    tuning   $11,922 vs SPY $17,687, DD 3.4%, 107 trades, twins 55% | per pick vs avg stock -0.66% (t -0.8), vs SPY -0.73% -> fail: did not beat SPY
1 week    holdout  $12,242 vs SPY $16,813, DD 2.2%, 71 trades, twins 85% | per pick vs avg stock +0.33% (t +0.2), vs SPY +0.32% -> fail: did not beat SPY
1 month   tuning   $11,787 vs SPY $17,687, DD 5.7%, 74 trades, twins 20% | per pick vs avg stock -2.78% (t -0.8), vs SPY -2.77% -> fail: did not beat SPY
1 month   holdout  $12,245 vs SPY $16,813, DD 3.7%, 59 trades, twins 5% | per pick vs avg stock -0.64% (t -0.2), vs SPY -0.53% -> fail: did not beat SPY
3 months  tuning   $13,529 vs SPY $17,687, DD 7.0%, 54 trades, twins 35% | per pick vs avg stock +2.07% (t +0.2), vs SPY +1.13% -> fail: did not beat SPY
3 months  holdout  $13,151 vs SPY $16,813, DD 6.7%, 55 trades, twins 15% | per pick vs avg stock -3.31% (t -0.3), vs SPY -2.43% -> fail: did not beat SPY

## stake raised 10%+ (427 tuning / 375 holdout signals)
1 week    tuning   $12,293 vs SPY $17,687, DD 5.0%, 388 trades, twins 60% | per pick vs avg stock -0.30% (t -0.6), vs SPY -0.34% -> fail: did not beat SPY
1 week    holdout  $12,771 vs SPY $16,813, DD 7.0%, 324 trades, twins 70% | per pick vs avg stock +0.15% (t +0.2), vs SPY +0.24% -> fail: did not beat SPY
1 month   tuning   $14,304 vs SPY $17,687, DD 10.5%, 339 trades, twins 75% | per pick vs avg stock -0.16% (t -0.1), vs SPY -0.30% -> fail: did not beat SPY; drawdown 10.5% (limit 10%)
1 month   holdout  $14,914 vs SPY $16,813, DD 9.4%, 248 trades, twins 80% | per pick vs avg stock -0.47% (t -0.2), vs SPY -0.20% -> fail: did not beat SPY
3 months  tuning   $17,420 vs SPY $17,687, DD 17.8%, 190 trades, twins 75% | per pick vs avg stock +1.83% (t +0.3), vs SPY +1.64% -> fail: did not beat SPY; drawdown 17.8% (limit 10%)
3 months  holdout  $16,747 vs SPY $16,813, DD 7.9%, 132 trades, twins 55% | per pick vs avg stock -2.53% (t -0.3), vs SPY -1.98% -> fail: did not beat SPY

## bought after a 10%+ 1-month drop (277 tuning / 303 holdout signals)
1 week    tuning   $12,499 vs SPY $17,687, DD 5.1%, 184 trades, twins 10% | per pick vs avg stock -0.74% (t -0.8), vs SPY -0.71% -> fail: did not beat SPY
1 week    holdout  $12,673 vs SPY $16,813, DD 4.8%, 197 trades, twins 65% | per pick vs avg stock -0.00% (t -0.0), vs SPY +0.14% -> fail: did not beat SPY
1 month   tuning   $13,031 vs SPY $17,687, DD 14.8%, 146 trades, twins 5% | per pick vs avg stock -1.75% (t -0.4), vs SPY -1.40% -> fail: did not beat SPY; drawdown 14.8% (limit 10%)
1 month   holdout  $13,399 vs SPY $16,813, DD 8.8%, 152 trades, twins 35% | per pick vs avg stock -1.53% (t -0.5), vs SPY -1.64% -> fail: did not beat SPY
3 months  tuning   $16,049 vs SPY $17,687, DD 15.1%, 119 trades, twins 65% | per pick vs avg stock +1.25% (t +0.1), vs SPY +1.26% -> fail: did not beat SPY; drawdown 15.1% (limit 10%)
3 months  holdout  $15,404 vs SPY $16,813, DD 10.5%, 113 trades, twins 20% | per pick vs avg stock -4.09% (t -0.3), vs SPY -3.94% -> fail: did not beat SPY; drawdown 10.5% (limit 10%)

## IMPOSSIBLE: bought on the trade date (1480 tuning / 1093 holdout signals)
1 week    tuning   $15,959 vs SPY $17,687, DD 8.0%, 892 trades, twins 85% | per pick vs avg stock +0.36% (t +1.0), vs SPY +0.37% -> fail: did not beat SPY
1 week    holdout  $15,530 vs SPY $16,813, DD 6.0%, 663 trades, twins 100% | per pick vs avg stock -0.21% (t -0.5), vs SPY -0.18% -> fail: did not beat SPY
1 month   tuning   $19,119 vs SPY $17,687, DD 17.6%, 502 trades, twins 95% | per pick vs avg stock +1.90% (t +1.0), vs SPY +1.93% -> fail: drawdown 17.6% (limit 10%)
1 month   holdout  $16,511 vs SPY $16,813, DD 8.0%, 330 trades, twins 55% | per pick vs avg stock -1.26% (t -0.5), vs SPY -1.21% -> fail: did not beat SPY
3 months  tuning   $18,818 vs SPY $17,687, DD 24.1%, 200 trades, twins 70% | per pick vs avg stock +5.80% (t +0.9), vs SPY +5.60% -> fail: drawdown 24.1% (limit 10%)
3 months  holdout  $17,512 vs SPY $16,813, DD 9.3%, 140 trades, twins 75% | per pick vs avg stock -3.17% (t -0.4), vs SPY -2.87% -> fail

39 checks; luck bar for t: 2.71
Passed tuning: none
Passed tuning AND holdout: none
