# Post-earnings drift: do big earnings winners keep beating SPY?
Source: api.nasdaq.com earnings calendar (2022-07-01..2026-12-11, 0 days failed). 8953 earnings reports in our list (506 stocks), 8832 with a surprise %. Beats: 6863, beats by 10%+: 2616.
Tuning 2022-10-14..2025-04-10, holdout 2025-04-11..2026-12-07. Dropped for broken price history: ECHO, MRNA.
Rule to pass: tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.

## all beats (surprise > 0) (3743 tuning / 2763 holdout signals)
2 weeks   tuning   $15,142 vs SPY $17,687, DD 15.8%, 903 trades, twins 30% | per pick vs avg stock -0.01% (t -0.0), vs SPY +0.04% -> fail: did not beat SPY; drawdown 15.8% (limit 10%)
2 weeks   holdout  $18,391 vs SPY $16,813, DD 9.3%, 617 trades, twins 100% | per pick vs avg stock -0.16% (t -0.2), vs SPY -0.05% -> pass
1 month   tuning   $17,116 vs SPY $17,687, DD 17.9%, 532 trades, twins 70% | per pick vs avg stock -0.01% (t -0.0), vs SPY +0.04% -> fail: did not beat SPY; drawdown 17.9% (limit 10%)
1 month   holdout  $19,097 vs SPY $16,813, DD 11.7%, 359 trades, twins 100% | per pick vs avg stock +0.08% (t +0.0), vs SPY +0.34% -> fail: drawdown 11.7% (limit 10%)
3 months  tuning   $16,930 vs SPY $17,687, DD 17.4%, 200 trades, twins 45% | per pick vs avg stock -0.52% (t -0.2), vs SPY -0.59% -> fail: did not beat SPY; drawdown 17.4% (limit 10%)
3 months  holdout  $18,039 vs SPY $16,813, DD 11.9%, 140 trades, twins 55% | per pick vs avg stock +0.68% (t +0.1), vs SPY +0.95% -> fail: drawdown 11.9% (limit 10%)

## beat by 10%+ (1424 tuning / 1054 holdout signals)
2 weeks   tuning   $14,659 vs SPY $17,687, DD 15.0%, 654 trades, twins 75% | per pick vs avg stock -0.02% (t -0.0), vs SPY -0.01% -> fail: did not beat SPY; drawdown 15.0% (limit 10%)
2 weeks   holdout  $16,418 vs SPY $16,813, DD 10.4%, 428 trades, twins 100% | per pick vs avg stock +0.57% (t +0.4), vs SPY +0.66% -> fail: did not beat SPY; drawdown 10.4% (limit 10%)
1 month   tuning   $15,728 vs SPY $17,687, DD 16.6%, 423 trades, twins 80% | per pick vs avg stock +0.18% (t +0.1), vs SPY +0.24% -> fail: did not beat SPY; drawdown 16.5% (limit 10%)
1 month   holdout  $18,176 vs SPY $16,813, DD 8.6%, 276 trades, twins 100% | per pick vs avg stock +1.38% (t +0.4), vs SPY +1.63% -> pass
3 months  tuning   $15,738 vs SPY $17,687, DD 18.2%, 200 trades, twins 30% | per pick vs avg stock +1.23% (t +0.2), vs SPY +1.13% -> fail: did not beat SPY; drawdown 18.2% (limit 10%)
3 months  holdout  $21,031 vs SPY $16,813, DD 11.2%, 140 trades, twins 95% | per pick vs avg stock +4.70% (t +0.2), vs SPY +5.01% -> fail: drawdown 11.2% (limit 10%)

## beat by 25%+ (541 tuning / 383 holdout signals)
2 weeks   tuning   $14,188 vs SPY $17,687, DD 10.6%, 424 trades, twins 55% | per pick vs avg stock -0.04% (t -0.0), vs SPY -0.07% -> fail: did not beat SPY; drawdown 10.6% (limit 10%)
2 weeks   holdout  $14,478 vs SPY $16,813, DD 7.3%, 268 trades, twins 95% | per pick vs avg stock +0.61% (t +0.3), vs SPY +0.83% -> fail: did not beat SPY
1 month   tuning   $16,123 vs SPY $17,687, DD 10.6%, 304 trades, twins 60% | per pick vs avg stock +0.17% (t +0.1), vs SPY +0.14% -> fail: did not beat SPY; drawdown 10.5% (limit 10%)
1 month   holdout  $16,143 vs SPY $16,813, DD 11.1%, 197 trades, twins 100% | per pick vs avg stock +2.10% (t +0.4), vs SPY +2.66% -> fail: did not beat SPY; drawdown 11.1% (limit 10%)
3 months  tuning   $16,022 vs SPY $17,687, DD 23.5%, 194 trades, twins 45% | per pick vs avg stock +1.98% (t +0.2), vs SPY +1.67% -> fail: did not beat SPY; drawdown 23.5% (limit 10%)
3 months  holdout  $23,351 vs SPY $16,813, DD 12.3%, 140 trades, twins 100% | per pick vs avg stock +7.22% (t +0.2), vs SPY +7.78% -> fail: drawdown 12.3% (limit 10%)

## beat 10%+ and day-1 up 3%+ (397 tuning / 280 holdout signals)
2 weeks   tuning   $15,401 vs SPY $17,687, DD 8.2%, 349 trades, twins 100% | per pick vs avg stock +0.53% (t +0.5), vs SPY +0.56% -> fail: did not beat SPY
2 weeks   holdout  $13,748 vs SPY $16,813, DD 7.2%, 234 trades, twins 95% | per pick vs avg stock +0.81% (t +0.5), vs SPY +0.96% -> fail: did not beat SPY
1 month   tuning   $15,718 vs SPY $17,687, DD 14.1%, 281 trades, twins 95% | per pick vs avg stock +0.54% (t +0.3), vs SPY +0.58% -> fail: did not beat SPY; drawdown 14.1% (limit 10%)
1 month   holdout  $14,941 vs SPY $16,813, DD 10.8%, 184 trades, twins 95% | per pick vs avg stock +1.84% (t +0.4), vs SPY +2.27% -> fail: did not beat SPY; drawdown 10.8% (limit 10%)
3 months  tuning   $20,860 vs SPY $17,687, DD 23.8%, 182 trades, twins 100% | per pick vs avg stock +2.47% (t +0.3), vs SPY +2.32% -> fail: drawdown 23.8% (limit 10%)
3 months  holdout  $18,917 vs SPY $16,813, DD 15.6%, 136 trades, twins 85% | per pick vs avg stock +0.09% (t +0.0), vs SPY +0.39% -> fail: drawdown 15.6% (limit 10%)

## beat 10%+ but day-1 down (622 tuning / 476 holdout signals)
2 weeks   tuning   $12,826 vs SPY $17,687, DD 12.9%, 460 trades, twins 5% | per pick vs avg stock -0.38% (t -0.4), vs SPY -0.38% -> fail: did not beat SPY; drawdown 12.9% (limit 10%)
2 weeks   holdout  $15,939 vs SPY $16,813, DD 7.1%, 305 trades, twins 100% | per pick vs avg stock +1.11% (t +0.7), vs SPY +1.24% -> fail: did not beat SPY
1 month   tuning   $15,811 vs SPY $17,687, DD 11.4%, 308 trades, twins 60% | per pick vs avg stock +0.10% (t +0.1), vs SPY +0.15% -> fail: did not beat SPY; drawdown 11.4% (limit 10%)
1 month   holdout  $15,586 vs SPY $16,813, DD 9.8%, 213 trades, twins 85% | per pick vs avg stock +1.71% (t +0.4), vs SPY +2.06% -> fail: did not beat SPY
3 months  tuning   $16,802 vs SPY $17,687, DD 17.5%, 196 trades, twins 45% | per pick vs avg stock +1.36% (t +0.2), vs SPY +1.19% -> fail: did not beat SPY; drawdown 17.5% (limit 10%)
3 months  holdout  $18,919 vs SPY $16,813, DD 12.2%, 140 trades, twins 75% | per pick vs avg stock +7.44% (t +0.2), vs SPY +7.81% -> fail: drawdown 12.2% (limit 10%)

## beat 10%+ two quarters in a row (722 tuning / 570 holdout signals)
2 weeks   tuning   $13,175 vs SPY $17,687, DD 11.5%, 485 trades, twins 0% | per pick vs avg stock -0.42% (t -0.5), vs SPY -0.40% -> fail: did not beat SPY; drawdown 11.5% (limit 10%)
2 weeks   holdout  $15,550 vs SPY $16,813, DD 6.7%, 332 trades, twins 100% | per pick vs avg stock +0.48% (t +0.3), vs SPY +0.59% -> fail: did not beat SPY
1 month   tuning   $14,749 vs SPY $17,687, DD 10.2%, 326 trades, twins 35% | per pick vs avg stock -0.16% (t -0.1), vs SPY -0.07% -> fail: did not beat SPY; drawdown 10.2% (limit 10%)
1 month   holdout  $15,816 vs SPY $16,813, DD 11.2%, 223 trades, twins 100% | per pick vs avg stock +1.16% (t +0.4), vs SPY +1.39% -> fail: did not beat SPY; drawdown 11.2% (limit 10%)
3 months  tuning   $14,865 vs SPY $17,687, DD 18.2%, 195 trades, twins 10% | per pick vs avg stock +0.72% (t +0.1), vs SPY +0.60% -> fail: did not beat SPY; drawdown 18.2% (limit 10%)
3 months  holdout  $18,596 vs SPY $16,813, DD 14.1%, 140 trades, twins 85% | per pick vs avg stock +1.06% (t +0.1), vs SPY +1.36% -> fail: drawdown 14.1% (limit 10%)

## earnings gap up 3%+ (650 tuning / 435 holdout signals)
2 weeks   tuning   $19,034 vs SPY $17,687, DD 12.9%, 497 trades, twins 100% | per pick vs avg stock +1.27% (t +1.3), vs SPY +1.31% -> fail: drawdown 12.9% (limit 10%)
2 weeks   holdout  $15,046 vs SPY $16,813, DD 6.5%, 302 trades, twins 95% | per pick vs avg stock +0.18% (t +0.1), vs SPY +0.24% -> fail: did not beat SPY
1 month   tuning   $17,937 vs SPY $17,687, DD 14.7%, 344 trades, twins 100% | per pick vs avg stock +1.43% (t +0.7), vs SPY +1.50% -> fail: drawdown 14.7% (limit 10%)
1 month   holdout  $15,632 vs SPY $16,813, DD 8.6%, 215 trades, twins 100% | per pick vs avg stock +0.40% (t +0.1), vs SPY +0.53% -> fail: did not beat SPY
3 months  tuning   $27,511 vs SPY $17,687, DD 22.9%, 200 trades, twins 100% | per pick vs avg stock +3.25% (t +0.4), vs SPY +3.19% -> fail: drawdown 22.9% (limit 10%)
3 months  holdout  $19,793 vs SPY $16,813, DD 18.2%, 140 trades, twins 95% | per pick vs avg stock +2.86% (t +0.2), vs SPY +2.81% -> fail: drawdown 18.2% (limit 10%)

## earnings gap up 5%+, closed above open (196 tuning / 132 holdout signals)
2 weeks   tuning   $14,963 vs SPY $17,687, DD 4.1%, 196 trades, twins 100% | per pick vs avg stock +1.35% (t +0.8), vs SPY +1.38% -> fail: did not beat SPY
2 weeks   holdout  $12,390 vs SPY $16,813, DD 6.2%, 132 trades, twins 100% | per pick vs avg stock +0.71% (t +0.2), vs SPY +0.71% -> fail: did not beat SPY
1 month   tuning   $17,380 vs SPY $17,687, DD 10.6%, 196 trades, twins 100% | per pick vs avg stock +2.43% (t +0.6), vs SPY +2.46% -> fail: did not beat SPY; drawdown 10.6% (limit 10%)
1 month   holdout  $15,090 vs SPY $16,813, DD 8.2%, 124 trades, twins 100% | per pick vs avg stock +2.70% (t +0.5), vs SPY +2.96% -> fail: did not beat SPY
3 months  tuning   $22,601 vs SPY $17,687, DD 20.0%, 163 trades, twins 100% | per pick vs avg stock +5.49% (t +0.4), vs SPY +5.42% -> fail: drawdown 20.0% (limit 10%)
3 months  holdout  $17,200 vs SPY $16,813, DD 18.4%, 106 trades, twins 90% | per pick vs avg stock +4.74% (t +0.2), vs SPY +4.56% -> fail: drawdown 18.4% (limit 10%)

## earnings day up 5%+ (554 tuning / 371 holdout signals)
2 weeks   tuning   $16,744 vs SPY $17,687, DD 11.3%, 459 trades, twins 100% | per pick vs avg stock +0.90% (t +1.0), vs SPY +0.98% -> fail: did not beat SPY; drawdown 11.3% (limit 10%)
2 weeks   holdout  $13,198 vs SPY $16,813, DD 7.0%, 283 trades, twins 65% | per pick vs avg stock +0.25% (t +0.1), vs SPY +0.25% -> fail: did not beat SPY
1 month   tuning   $19,536 vs SPY $17,687, DD 11.4%, 321 trades, twins 100% | per pick vs avg stock +1.19% (t +0.6), vs SPY +1.32% -> fail: drawdown 11.4% (limit 10%)
1 month   holdout  $14,540 vs SPY $16,813, DD 10.0%, 204 trades, twins 95% | per pick vs avg stock +0.35% (t +0.1), vs SPY +0.47% -> fail: did not beat SPY; drawdown 10.0% (limit 10%)
3 months  tuning   $28,265 vs SPY $17,687, DD 22.3%, 200 trades, twins 100% | per pick vs avg stock +3.94% (t +0.5), vs SPY +4.00% -> fail: drawdown 22.3% (limit 10%)
3 months  holdout  $20,199 vs SPY $16,813, DD 20.3%, 140 trades, twins 95% | per pick vs avg stock +2.26% (t +0.1), vs SPY +2.29% -> fail: drawdown 20.3% (limit 10%)

## fast: beat 10%+, buy reaction-day open (1423 tuning / 1054 holdout signals)
2 weeks   tuning   $15,489 vs SPY $17,687, DD 11.8%, 656 trades, twins 90% | per pick vs avg stock +0.06% (t +0.1), vs SPY +0.09% -> fail: did not beat SPY; drawdown 11.8% (limit 10%)
2 weeks   holdout  $17,464 vs SPY $16,813, DD 11.3%, 426 trades, twins 100% | per pick vs avg stock +0.82% (t +0.5), vs SPY +0.90% -> fail: drawdown 11.3% (limit 10%)
1 month   tuning   $15,990 vs SPY $17,687, DD 14.3%, 426 trades, twins 85% | per pick vs avg stock +0.26% (t +0.2), vs SPY +0.32% -> fail: did not beat SPY; drawdown 14.3% (limit 10%)
1 month   holdout  $19,543 vs SPY $16,813, DD 10.7%, 274 trades, twins 100% | per pick vs avg stock +1.59% (t +0.4), vs SPY +1.89% -> fail: drawdown 10.7% (limit 10%)
3 months  tuning   $15,885 vs SPY $17,687, DD 18.0%, 200 trades, twins 30% | per pick vs avg stock +1.48% (t +0.3), vs SPY +1.40% -> fail: did not beat SPY; drawdown 18.0% (limit 10%)
3 months  holdout  $19,839 vs SPY $16,813, DD 11.5%, 140 trades, twins 90% | per pick vs avg stock +5.42% (t +0.2), vs SPY +5.73% -> fail: drawdown 11.5% (limit 10%)

## fast: beat 25%+, buy reaction-day open (541 tuning / 383 holdout signals)
2 weeks   tuning   $14,278 vs SPY $17,687, DD 10.9%, 424 trades, twins 70% | per pick vs avg stock -0.04% (t -0.0), vs SPY -0.06% -> fail: did not beat SPY; drawdown 10.9% (limit 10%)
2 weeks   holdout  $15,179 vs SPY $16,813, DD 7.8%, 268 trades, twins 100% | per pick vs avg stock +0.87% (t +0.4), vs SPY +1.00% -> fail: did not beat SPY
1 month   tuning   $16,281 vs SPY $17,687, DD 11.4%, 304 trades, twins 60% | per pick vs avg stock +0.25% (t +0.1), vs SPY +0.22% -> fail: did not beat SPY; drawdown 11.4% (limit 10%)
1 month   holdout  $16,309 vs SPY $16,813, DD 10.7%, 197 trades, twins 100% | per pick vs avg stock +2.08% (t +0.4), vs SPY +2.65% -> fail: did not beat SPY; drawdown 10.7% (limit 10%)
3 months  tuning   $16,162 vs SPY $17,687, DD 21.6%, 193 trades, twins 55% | per pick vs avg stock +1.98% (t +0.3), vs SPY +1.66% -> fail: did not beat SPY; drawdown 21.6% (limit 10%)
3 months  holdout  $23,941 vs SPY $16,813, DD 10.7%, 140 trades, twins 100% | per pick vs avg stock +7.66% (t +0.2), vs SPY +8.16% -> fail: drawdown 10.7% (limit 10%)

33 checks; luck bar for t: 2.64
Passed tuning: none
Passed tuning AND holdout: none
