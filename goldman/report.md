# Do Goldman Sachs-style strategies beat SPY?
Tuning 2022-10-14..2025-04-10, holdout 2025-04-11..2026-12-07. SPY's own max drawdown: tuning 18.8%, holdout 11.5%. Fundamentals for 512 of 514 stocks.
Pass = tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.
Caveat: the stock list is today's S&P 500 + Nasdaq-100 (survivorship flatters buying); random twins control for it.

## A. Goldman's own public strategy funds vs SPY (real prices, dividends included)
| Fund | Window | Fund $12k grew to | SPY | Fund max drawdown | SPY max drawdown |
|---|---|---|---|---|---|
| GVIP Hedge Fund VIP | since 2016-11 (2016-11-03..2026-12-11) | $47,394 | $46,988 | 37.2% | 33.8% |
| GVIP Hedge Fund VIP | tuning years (2022-10-14..2025-04-10) | $19,338 | $17,696 | 23.3% | 18.8% |
| GVIP Hedge Fund VIP | holdout (2025-04-11..2026-12-07) | $16,635 | $16,821 | 26.0% | 11.5% |
| GSLC ActiveBeta factors | since 2016-08 (2016-08-10..2026-12-11) | $42,807 | $45,424 | 33.7% | 33.8% |
| GSLC ActiveBeta factors | tuning years (2022-10-14..2025-04-10) | $17,480 | $17,696 | 18.7% | 18.8% |
| GSLC ActiveBeta factors | holdout (2025-04-11..2026-12-07) | $16,396 | $16,821 | 10.6% | 11.5% |
| GSUS plain index (control) | since 2020-05 (2020-05-18..2026-12-11) | $31,683 | $31,579 | 25.6% | 24.5% |
| GSUS plain index (control) | tuning years (2022-10-14..2025-04-10) | $17,867 | $17,696 | 19.1% | 18.8% |
| GSUS plain index (control) | holdout (2025-04-11..2026-12-07) | $16,767 | $16,821 | 11.9% | 11.5% |

## B. Home-made Hedge Fund VIP basket (most-held top-10 names in our funds' 13Fs), quarterly, top 20

### VIP basket from 20 stock pickers
- tuning: $18,019 vs SPY $17,687, DD 11.8%, 100 trades, twins 100% | per pick vs avg stock +3.64% (t +1.4), vs SPY +3.23% -> fail: drawdown 11.9% (limit 10%)
- holdout: $12,860 vs SPY $16,813, DD 15.5%, 80 trades, twins 5% | per pick vs avg stock -3.88% (t -0.9), vs SPY -3.17% -> fail: did not beat SPY; drawdown 15.5% (limit 10%)

### VIP basket from all 25 funds
- tuning: $19,282 vs SPY $17,687, DD 11.1%, 100 trades, twins 100% | per pick vs avg stock +4.47% (t +1.9), vs SPY +4.06% -> fail: drawdown 11.1% (limit 10%)
- holdout: $13,031 vs SPY $16,813, DD 14.3%, 80 trades, twins 5% | per pick vs avg stock -2.77% (t -0.6), vs SPY -2.06% -> fail: did not beat SPY; drawdown 14.3% (limit 10%)

## C. Goldman ActiveBeta factors on our 514 stocks, monthly, top 20

### 4-factor blend (ActiveBeta-style)
- tuning: $16,577 vs SPY $17,687, DD 11.8%, 580 trades, twins 65% | per pick vs avg stock -0.01% (t -0.0), vs SPY -0.03% -> fail: did not beat SPY; drawdown 11.8% (limit 10%)
- holdout: $14,945 vs SPY $16,813, DD 10.4%, 400 trades, twins 5% | per pick vs avg stock -0.96% (t -0.5), vs SPY -0.80% -> fail: did not beat SPY; drawdown 10.4% (limit 10%)

### 4-factor blend (ActiveBeta-style) + SPY trend switch
- tuning: $16,776 vs SPY $17,687, DD 9.7%, 540 trades, twins 60% | per pick vs avg stock -0.11% (t -0.1), vs SPY -0.12% -> fail: did not beat SPY
- holdout: $12,890 vs SPY $16,813, DD 8.2%, 340 trades, twins 10% | per pick vs avg stock -0.69% (t -0.4), vs SPY -0.34% -> fail: did not beat SPY

### low volatility
- tuning: $14,075 vs SPY $17,687, DD 15.2%, 580 trades, twins 15% | per pick vs avg stock -0.66% (t -0.2), vs SPY -0.68% -> fail: did not beat SPY; drawdown 15.2% (limit 10%)
- holdout: $12,609 vs SPY $16,813, DD 14.1%, 400 trades, twins 0% | per pick vs avg stock -1.83% (t -0.5), vs SPY -1.66% -> fail: did not beat SPY; drawdown 14.1% (limit 10%)

### low volatility + SPY trend switch
- tuning: $13,829 vs SPY $17,687, DD 15.2%, 540 trades, twins 15% | per pick vs avg stock -0.83% (t -0.3), vs SPY -0.85% -> fail: did not beat SPY; drawdown 15.2% (limit 10%)
- holdout: $12,214 vs SPY $16,813, DD 14.9%, 340 trades, twins 5% | per pick vs avg stock -0.98% (t -0.3), vs SPY -0.64% -> fail: did not beat SPY; drawdown 14.9% (limit 10%)

### momentum
- tuning: $30,442 vs SPY $17,687, DD 31.8%, 580 trades, twins 100% | per pick vs avg stock +2.68% (t +0.5), vs SPY +2.66% -> fail: drawdown 31.8% (limit 10%)
- holdout: $28,702 vs SPY $16,813, DD 43.3%, 400 trades, twins 100% | per pick vs avg stock +3.02% (t +0.4), vs SPY +3.18% -> fail: drawdown 43.3% (limit 10%)

### momentum (top 50)
- tuning: $20,192 vs SPY $17,687, DD 29.3%, 1450 trades, twins 100% | per pick vs avg stock +0.95% (t +0.3), vs SPY +0.93% -> fail: drawdown 29.3% (limit 10%)
- holdout: $25,050 vs SPY $16,813, DD 27.9%, 1000 trades, twins 100% | per pick vs avg stock +2.00% (t +0.4), vs SPY +2.16% -> fail: drawdown 27.9% (limit 10%)

### momentum + SPY trend switch
- tuning: $35,269 vs SPY $17,687, DD 27.2%, 540 trades, twins 100% | per pick vs avg stock +3.03% (t +0.6), vs SPY +3.02% -> fail: drawdown 27.2% (limit 10%)
- holdout: $17,061 vs SPY $16,813, DD 42.3%, 340 trades, twins 95% | per pick vs avg stock +1.57% (t +0.2), vs SPY +1.91% -> fail: drawdown 42.3% (limit 10%)

### momentum in the calmer half
- tuning: $15,891 vs SPY $17,687, DD 11.5%, 580 trades, twins 60% | per pick vs avg stock -0.23% (t -0.1), vs SPY -0.25% -> fail: did not beat SPY; drawdown 11.5% (limit 10%)
- holdout: $14,618 vs SPY $16,813, DD 7.8%, 400 trades, twins 5% | per pick vs avg stock -1.13% (t -0.6), vs SPY -0.97% -> fail: did not beat SPY

### momentum in the calmer half + SPY trend switch
- tuning: $15,965 vs SPY $17,687, DD 9.4%, 540 trades, twins 45% | per pick vs avg stock -0.30% (t -0.2), vs SPY -0.31% -> fail: did not beat SPY
- holdout: $12,741 vs SPY $16,813, DD 7.9%, 340 trades, twins 5% | per pick vs avg stock -0.76% (t -0.4), vs SPY -0.41% -> fail: did not beat SPY

### quality
- tuning: $13,351 vs SPY $17,687, DD 24.1%, 580 trades, twins 10% | per pick vs avg stock -0.62% (t -0.3), vs SPY -0.64% -> fail: did not beat SPY; drawdown 24.1% (limit 10%)
- holdout: $14,988 vs SPY $16,813, DD 13.7%, 400 trades, twins 5% | per pick vs avg stock -0.74% (t -0.4), vs SPY -0.58% -> fail: did not beat SPY; drawdown 13.7% (limit 10%)

### quality + SPY trend switch
- tuning: $14,006 vs SPY $17,687, DD 15.5%, 540 trades, twins 15% | per pick vs avg stock -0.71% (t -0.4), vs SPY -0.73% -> fail: did not beat SPY; drawdown 15.5% (limit 10%)
- holdout: $12,358 vs SPY $16,813, DD 15.8%, 340 trades, twins 5% | per pick vs avg stock -0.84% (t -0.4), vs SPY -0.49% -> fail: did not beat SPY; drawdown 15.8% (limit 10%)

### value
- tuning: $22,409 vs SPY $17,687, DD 14.8%, 580 trades, twins 100% | per pick vs avg stock +1.28% (t +0.6), vs SPY +1.26% -> fail: drawdown 14.9% (limit 10%)
- holdout: $19,536 vs SPY $16,813, DD 10.4%, 400 trades, twins 95% | per pick vs avg stock +0.48% (t +0.3), vs SPY +0.64% -> fail: drawdown 10.4% (limit 10%)

### value + SPY trend switch
- tuning: $24,253 vs SPY $17,687, DD 10.7%, 540 trades, twins 100% | per pick vs avg stock +1.33% (t +0.6), vs SPY +1.32% -> fail: drawdown 10.7% (limit 10%)
- holdout: $15,941 vs SPY $16,813, DD 10.4%, 340 trades, twins 70% | per pick vs avg stock +0.61% (t +0.3), vs SPY +0.96% -> fail: did not beat SPY; drawdown 10.4% (limit 10%)

## D. Trend following on SPY itself (in SPY above the average, cash below)
- 200-day average tuning: $15,833 vs SPY $17,696, DD 9.7%, 16 switches -> fail
- 200-day average holdout: $14,199 vs SPY $16,821, DD 9.2%, 6 switches -> fail
- 10-month average tuning: $16,018 vs SPY $17,696, DD 10.0%, 14 switches -> fail
- 10-month average holdout: $14,448 vs SPY $16,821, DD 9.2%, 10 switches -> fail

17 checks; luck bar for t: 2.38. Passed both: none.
