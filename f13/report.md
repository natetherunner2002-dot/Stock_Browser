# Chase: does buying what famous investors buy (13F) beat SPY?
Source: SEC EDGAR 13F-HR (originals), CUSIP->ticker via OpenFIGI. 633 quarterly filings from 25 funds; 1583 CUSIPs mapped to tickers. 24486 buys (new or bigger positions) in our 514-stock list. Median delay quarter end -> filing: 45 days.
Funds: Warren Buffett (26), Stanley Druckenmiller (26), Bill Ackman (24), Michael Burry (22), David Tepper (26), Philippe Laffont (26), Chase Coleman (26), Dan Loeb (26), David Einhorn (15), Seth Klarman (26), Andreas Halvorsen (26), Stephen Mandel (26), George Soros (26), Carl Icahn (26), Bill Nygren (26), Chuck Akre (26), Mason Morfit (26), Chris Hohn (26), Li Lu (26), Cathie Wood (26), Ray Dalio (26), Ken Griffin (26), Jim Simons (26), Steve Cohen (26), Israel Englander (26).
Tuning 2022-10-14..2025-04-10, holdout 2025-04-11..2026-12-07. Dropped for broken price history: ECHO, MRNA.
Pass = tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.

## stock pickers: new positions (573 tuning / 455 holdout signals)
1 month   tuning   $13,717 vs SPY $17,687, DD 15.5%, 204 trades, twins 90% | per pick vs avg stock -0.08% (t -0.0), vs SPY -0.10% -> fail: did not beat SPY; drawdown 15.5% (limit 10%)
1 month   holdout  $12,023 vs SPY $16,813, DD 16.7%, 140 trades, twins 45% | per pick vs avg stock +1.58% (t +0.3), vs SPY +1.85% -> fail: did not beat SPY; drawdown 16.7% (limit 10%)
3 months  tuning   $19,101 vs SPY $17,687, DD 11.0%, 117 trades, twins 100% | per pick vs avg stock +1.40% (t +0.3), vs SPY +0.85% -> fail: drawdown 11.0% (limit 10%)
3 months  holdout  $15,673 vs SPY $16,813, DD 10.4%, 109 trades, twins 50% | per pick vs avg stock -2.46% (t -0.2), vs SPY -2.55% -> fail: did not beat SPY; drawdown 10.4% (limit 10%)
6 months  tuning   $14,917 vs SPY $17,687, DD 20.6%, 81 trades, twins 95% | per pick vs avg stock +2.82% (t +0.5), vs SPY +2.37% -> fail: did not beat SPY; drawdown 20.6% (limit 10%)
6 months  holdout  $15,154 vs SPY $16,813, DD 12.7%, 60 trades, twins 50% | per pick vs avg stock -8.63% (t -0.5), vs SPY -5.71% -> fail: did not beat SPY; drawdown 12.7% (limit 10%)

## stock pickers: new or added 50%+ (807 tuning / 635 holdout signals)
1 month   tuning   $14,058 vs SPY $17,687, DD 14.1%, 206 trades, twins 100% | per pick vs avg stock +0.81% (t +0.2), vs SPY +0.88% -> fail: did not beat SPY; drawdown 14.0% (limit 10%)
1 month   holdout  $11,932 vs SPY $16,813, DD 17.7%, 140 trades, twins 15% | per pick vs avg stock +0.91% (t +0.3), vs SPY +1.33% -> fail: did not beat SPY; drawdown 17.7% (limit 10%)
3 months  tuning   $20,054 vs SPY $17,687, DD 13.4%, 135 trades, twins 100% | per pick vs avg stock +4.61% (t +0.6), vs SPY +4.16% -> fail: drawdown 13.4% (limit 10%)
3 months  holdout  $13,918 vs SPY $16,813, DD 14.8%, 120 trades, twins 5% | per pick vs avg stock -2.47% (t -0.3), vs SPY -1.87% -> fail: did not beat SPY; drawdown 14.9% (limit 10%)
6 months  tuning   $16,886 vs SPY $17,687, DD 22.2%, 87 trades, twins 100% | per pick vs avg stock +10.87% (t +0.9), vs SPY +10.26% -> fail: did not beat SPY; drawdown 22.3% (limit 10%)
6 months  holdout  $12,895 vs SPY $16,813, DD 18.0%, 65 trades, twins 5% | per pick vs avg stock -7.52% (t -0.8), vs SPY -4.64% -> fail: did not beat SPY; drawdown 18.0% (limit 10%)

## stock pickers: conviction buys (3%+ of fund) (224 tuning / 143 holdout signals)
1 month   tuning   $13,827 vs SPY $17,687, DD 15.3%, 194 trades, twins 80% | per pick vs avg stock +1.55% (t +0.2), vs SPY +1.60% -> fail: did not beat SPY; drawdown 15.3% (limit 10%)
1 month   holdout  $12,636 vs SPY $16,813, DD 11.9%, 129 trades, twins 50% | per pick vs avg stock +0.65% (t +0.2), vs SPY +0.94% -> fail: did not beat SPY; drawdown 11.9% (limit 10%)
3 months  tuning   $21,168 vs SPY $17,687, DD 10.6%, 107 trades, twins 100% | per pick vs avg stock +12.77% (t +0.7), vs SPY +12.28% -> fail: drawdown 10.6% (limit 10%)
3 months  holdout  $13,850 vs SPY $16,813, DD 11.4%, 89 trades, twins 0% | per pick vs avg stock -1.27% (t -0.2), vs SPY -0.60% -> fail: did not beat SPY; drawdown 11.4% (limit 10%)
6 months  tuning   $17,682 vs SPY $17,687, DD 23.0%, 81 trades, twins 100% | per pick vs avg stock +12.76% (t +0.7), vs SPY +11.81% -> fail: did not beat SPY; drawdown 23.0% (limit 10%)
6 months  holdout  $12,293 vs SPY $16,813, DD 21.4%, 58 trades, twins 0% | per pick vs avg stock -9.89% (t -1.0), vs SPY -6.49% -> fail: did not beat SPY; drawdown 21.4% (limit 10%)

## 2+ stock pickers bought the same quarter (190 tuning / 159 holdout signals)
1 month   tuning   $13,842 vs SPY $17,687, DD 16.1%, 186 trades, twins 90% | per pick vs avg stock +0.63% (t +0.2), vs SPY +0.35% -> fail: did not beat SPY; drawdown 16.1% (limit 10%)
1 month   holdout  $12,593 vs SPY $16,813, DD 13.5%, 135 trades, twins 75% | per pick vs avg stock +1.36% (t +1.0), vs SPY +1.30% -> fail: did not beat SPY; drawdown 13.5% (limit 10%)
3 months  tuning   $21,281 vs SPY $17,687, DD 13.5%, 100 trades, twins 100% | per pick vs avg stock +6.38% (t +1.5), vs SPY +5.92% -> fail: drawdown 13.5% (limit 10%)
3 months  holdout  $14,155 vs SPY $16,813, DD 13.5%, 86 trades, twins 5% | per pick vs avg stock -1.40% (t -0.3), vs SPY -1.83% -> fail: did not beat SPY; drawdown 13.5% (limit 10%)
6 months  tuning   $19,172 vs SPY $17,687, DD 24.6%, 80 trades, twins 100% | per pick vs avg stock +13.42% (t +2.9), vs SPY +12.56% -> fail: drawdown 24.6% (limit 10%)
6 months  holdout  $12,847 vs SPY $16,813, DD 18.5%, 59 trades, twins 5% | per pick vs avg stock -3.80% (t -0.4), vs SPY -0.92% -> fail: did not beat SPY; drawdown 18.5% (limit 10%)

## stock pickers: top-10 holdings (clone) (838 tuning / 578 holdout signals)
1 month   tuning   $14,814 vs SPY $17,687, DD 16.3%, 208 trades, twins 90% | per pick vs avg stock +0.76% (t +0.1), vs SPY +0.73% -> fail: did not beat SPY; drawdown 16.3% (limit 10%)
1 month   holdout  $13,368 vs SPY $16,813, DD 11.3%, 140 trades, twins 85% | per pick vs avg stock +2.18% (t +0.7), vs SPY +2.52% -> fail: did not beat SPY; drawdown 11.3% (limit 10%)
3 months  tuning   $18,776 vs SPY $17,687, DD 13.0%, 149 trades, twins 95% | per pick vs avg stock +4.93% (t +0.4), vs SPY +4.53% -> fail: drawdown 13.0% (limit 10%)
3 months  holdout  $14,389 vs SPY $16,813, DD 19.4%, 120 trades, twins 10% | per pick vs avg stock +2.86% (t +0.3), vs SPY +3.29% -> fail: did not beat SPY; drawdown 19.4% (limit 10%)
6 months  tuning   $19,208 vs SPY $17,687, DD 21.0%, 92 trades, twins 95% | per pick vs avg stock +7.55% (t +0.6), vs SPY +6.94% -> fail: drawdown 21.0% (limit 10%)
6 months  holdout  $15,119 vs SPY $16,813, DD 17.0%, 72 trades, twins 45% | per pick vs avg stock -1.11% (t -0.1), vs SPY +1.48% -> fail: did not beat SPY; drawdown 17.0% (limit 10%)

## Buffett (Berkshire) buys (23 tuning / 27 holdout signals)
1 month   tuning   $12,126 vs SPY $17,687, DD 1.3%, 23 trades, twins 40% | per pick vs avg stock -0.53% (t -0.1), vs SPY -1.21% -> fail: only 23 trades (need 50); did not beat SPY
1 month   holdout  $11,782 vs SPY $16,813, DD 2.7%, 27 trades, twins 25% | per pick vs avg stock -0.59% (t -0.2), vs SPY -0.52% -> fail: only 27 trades (need 50); did not beat SPY
3 months  tuning   $12,059 vs SPY $17,687, DD 3.5%, 18 trades, twins 45% | per pick vs avg stock -3.24% (t -0.4), vs SPY -3.93% -> fail: only 18 trades (need 50); did not beat SPY
3 months  holdout  $11,769 vs SPY $16,813, DD 2.6%, 20 trades, twins 5% | per pick vs avg stock -9.37% (t -6.0), vs SPY -8.78% -> fail: only 20 trades (need 50); did not beat SPY
6 months  tuning   $12,046 vs SPY $17,687, DD 6.9%, 17 trades, twins 25% | per pick vs avg stock -11.17% (t -1.1), vs SPY -12.57% -> fail: only 17 trades (need 50); did not beat SPY
6 months  holdout  $11,850 vs SPY $16,813, DD 4.8%, 19 trades, twins 15% | per pick vs avg stock -16.95% (t -4.1), vs SPY -14.26% -> fail: only 19 trades (need 50); did not beat SPY

## multi-strategy funds: new positions, names pickers also held (control) (1439 tuning / 1166 holdout signals)
1 month   tuning   $11,344 vs SPY $17,687, DD 11.5%, 200 trades, twins 0% | per pick vs avg stock -0.60% (t -1.0), vs SPY -1.00% -> fail: did not beat SPY; drawdown 11.5% (limit 10%)
1 month   holdout  $11,930 vs SPY $16,813, DD 11.6%, 140 trades, twins 60% | per pick vs avg stock +0.21% (t +0.3), vs SPY +0.27% -> fail: did not beat SPY; drawdown 11.6% (limit 10%)
3 months  tuning   $16,987 vs SPY $17,687, DD 11.6%, 140 trades, twins 55% | per pick vs avg stock +0.47% (t +0.3), vs SPY -0.10% -> fail: did not beat SPY; drawdown 11.6% (limit 10%)
3 months  holdout  $15,384 vs SPY $16,813, DD 10.7%, 120 trades, twins 95% | per pick vs avg stock +0.64% (t +0.3), vs SPY +0.68% -> fail: did not beat SPY; drawdown 10.7% (limit 10%)
6 months  tuning   $17,444 vs SPY $17,687, DD 17.4%, 100 trades, twins 90% | per pick vs avg stock +1.66% (t +0.5), vs SPY +0.78% -> fail: did not beat SPY; drawdown 17.4% (limit 10%)
6 months  holdout  $14,692 vs SPY $16,813, DD 13.0%, 60 trades, twins 85% | per pick vs avg stock +1.81% (t +0.4), vs SPY +4.05% -> fail: did not beat SPY; drawdown 13.0% (limit 10%)

## IMPOSSIBLE: conviction buys at the quarter end (219 tuning / 118 holdout signals)
1 month   tuning   $15,397 vs SPY $17,687, DD 12.2%, 192 trades, twins 95% | per pick vs avg stock +1.64% (t +0.7), vs SPY +1.89% -> fail: did not beat SPY; drawdown 12.2% (limit 10%)
1 month   holdout  $12,779 vs SPY $16,813, DD 10.9%, 111 trades, twins 5% | per pick vs avg stock -1.51% (t -0.4), vs SPY -1.17% -> fail: did not beat SPY; drawdown 10.9% (limit 10%)
3 months  tuning   $18,474 vs SPY $17,687, DD 17.1%, 135 trades, twins 95% | per pick vs avg stock +3.64% (t +0.9), vs SPY +3.52% -> fail: drawdown 17.1% (limit 10%)
3 months  holdout  $11,741 vs SPY $16,813, DD 19.1%, 95 trades, twins 5% | per pick vs avg stock +1.17% (t +0.3), vs SPY +1.06% -> fail: did not beat SPY; drawdown 19.1% (limit 10%)
6 months  tuning   $21,074 vs SPY $17,687, DD 20.5%, 78 trades, twins 95% | per pick vs avg stock +8.00% (t +1.2), vs SPY +7.40% -> fail: drawdown 20.5% (limit 10%)
6 months  holdout  $13,991 vs SPY $16,813, DD 12.4%, 57 trades, twins 15% | per pick vs avg stock -0.90% (t -0.2), vs SPY +0.25% -> fail: did not beat SPY; drawdown 12.4% (limit 10%)

24 checks; luck bar for t: 2.52
Passed tuning: none
Passed tuning AND holdout: none
