# Crowded-trade study (2026-12-07)

Tuning 2022-10-14..2025-04-10, holdout 2025-04-11..2026-12-07. 514 stocks.
Short interest coverage (stock-days with a usable FINRA file): tuning 97%, holdout 99%.

Days-to-cover in tuning: median 2.6, 90th pct 5.2, 99th 9.7

## Tuning years: 152 variants (signal families 38 x rule shapes 4)
Edge needed to beat luck from trying 152 variants: t >= 3.17 vs the average stock.
Passed the money bar on tuning: 0. With t >= 3.17 as well: 0.

Best 15 by edge over the average stock:
```
fail follow shorts top5% dn_lo10 bear s20h10stNone 2022-10-14..2025-04-10 trades  158  win  37.3%  avg -1.20% (t -2.4) vs avg stock +0.92% (t +2.1)  $10,881 vs SPY $17,687  DD 12.2% (SPY 18.8%)
fail squeeze top10% dtc up_cross20 s10h5stNone 2022-10-14..2025-04-10 trades  973  win  53.9%  avg +0.42% (t +2.5) vs avg stock +0.24% (t +1.7)  $17,306 vs SPY $17,687  DD 16.6% (SPY 18.8%)
fail follow shorts top5% dn_cross5 bear s10h10st8 2022-10-14..2025-04-10 trades  107  win  38.3%  avg -0.78% (t -1.0) vs avg stock +1.12% (t +1.7)  $10,904 vs SPY $17,687  DD 18.9% (SPY 18.8%)
fail follow shorts top5% dn_cross5 bear s20h10stNone 2022-10-14..2025-04-10 trades  163  win  38.0%  avg -1.41% (t -2.0) vs avg stock +0.78% (t +1.3)  $10,586 vs SPY $17,687  DD 18.7% (SPY 18.8%)
fail squeeze top10% dtc up_bounce s10h5stNone 2022-10-14..2025-04-10 trades  531  win  54.4%  avg +0.75% (t +2.6) vs avg stock +0.34% (t +1.3)  $17,400 vs SPY $17,687  DD 9.0% (SPY 18.8%)
fail follow shorts top10% dn_cross5 bear s10h10st8 2022-10-14..2025-04-10 trades  114  win  36.8%  avg -1.08% (t -1.6) vs avg stock +0.62% (t +1.1)  $10,558 vs SPY $17,687  DD 21.2% (SPY 18.8%)
fail squeeze top10% dtc up_bounce s10h10st8 2022-10-14..2025-04-10 trades  391  win  54.5%  avg +1.29% (t +2.8) vs avg stock +0.44% (t +1.1)  $18,990 vs SPY $17,687  DD 16.2% (SPY 18.8%)
fail squeeze top10% dtc up_cross20 s10h10st8 2022-10-14..2025-04-10 trades  601  win  56.9%  avg +0.72% (t +2.7) vs avg stock +0.20% (t +0.9)  $17,761 vs SPY $17,687  DD 19.2% (SPY 18.8%)
fail follow shorts top5% dn_lo10 bear s10h5stNone 2022-10-14..2025-04-10 trades  135  win  40.0%  avg -0.59% (t -1.3) vs avg stock +0.30% (t +0.8)  $11,030 vs SPY $17,687  DD 15.4% (SPY 18.8%)
fail squeeze top10% si_vol up_cross20 s20h10stNone 2022-10-14..2025-04-10 trades 1002  win  54.7%  avg +0.55% (t +2.7) vs avg stock +0.11% (t +0.7)  $15,301 vs SPY $17,687  DD 15.7% (SPY 18.8%)
fail follow shorts top5% dn_cross5 bear s10h5stNone 2022-10-14..2025-04-10 trades  164  win  40.2%  avg -0.72% (t -1.6) vs avg stock +0.24% (t +0.6)  $10,602 vs SPY $17,687  DD 17.8% (SPY 18.8%)
fail fade run-up top2% dn_lo10 bear s10h5stNone 2022-10-14..2025-04-10 trades   43  win  48.8%  avg +0.55% (t +0.4) vs avg stock +0.61% (t +0.6)  $12,220 vs SPY $17,687  DD 8.0% (SPY 18.8%)
fail squeeze top10% dtc up_bounce s10h20stNone 2022-10-14..2025-04-10 trades  246  win  52.4%  avg +2.44% (t +2.2) vs avg stock +0.59% (t +0.6)  $19,833 vs SPY $17,687  DD 24.3% (SPY 18.8%)
fail fade run-up top5% dn_lo10 bear s10h5stNone 2022-10-14..2025-04-10 trades   84  win  39.3%  avg -0.12% (t -0.2) vs avg stock +0.33% (t +0.5)  $11,779 vs SPY $17,687  DD 12.1% (SPY 18.8%)
fail follow shorts top5% dn_lo10 bear s10h20stNone 2022-10-14..2025-04-10 trades   75  win  32.0%  avg -2.75% (t -1.9) vs avg stock +0.55% (t +0.5)  $9,469 vs SPY $17,687  DD 30.8% (SPY 18.8%)
```

By family (tuning): variants, passed, median avg/trade, median edge vs avg stock, best $
- squeeze: 48, 0 passed, avg +0.50%/trade, edge -0.17%, best $19,833 (SPY $17,687)
- follow shorts: 32, 0 passed, avg -1.10%/trade, edge -0.15%, best $11,030 (SPY $17,687)
- fade run-up: 72, 0 passed, avg -1.38%/trade, edge -0.63%, best $12,220 (SPY $17,687)

## Holdout (scored once) + random twins
```
follow shorts top5% dn_lo10 bear s20h10stNone
  tuning  fail follow shorts top5% dn_lo10 bear s20h10stNone 2022-10-14..2025-04-10 trades  158  win  37.3%  avg -1.20% (t -2.4) vs avg stock +0.92% (t +2.1)  $10,881 vs SPY $17,687  DD 12.2% (SPY 18.8%)
  holdout fail follow shorts top5% dn_lo10 bear s20h10stNone 2025-04-11..2026-12-07 trades   57  win  19.3%  avg -2.98% (t -4.1) vs avg stock +0.12% (t +0.2)  $11,010 vs SPY $16,813  DD 8.8% (SPY 11.5%)
  beat random twins: tuning 100%, holdout 95%  => does not pass
squeeze top10% dtc up_cross20 s10h5stNone
  tuning  fail squeeze top10% dtc up_cross20 s10h5stNone 2022-10-14..2025-04-10 trades  973  win  53.9%  avg +0.42% (t +2.5) vs avg stock +0.24% (t +1.7)  $17,306 vs SPY $17,687  DD 16.6% (SPY 18.8%)
  holdout fail squeeze top10% dtc up_cross20 s10h5stNone 2025-04-11..2026-12-07 trades  694  win  49.7%  avg +0.03% (t +0.2) vs avg stock -0.31% (t -2.1)  $11,988 vs SPY $16,813  DD 12.1% (SPY 11.5%)
  beat random twins: tuning 100%, holdout 10%  => does not pass
follow shorts top5% dn_cross5 bear s10h10st8
  tuning  fail follow shorts top5% dn_cross5 bear s10h10st8 2022-10-14..2025-04-10 trades  107  win  38.3%  avg -0.78% (t -1.0) vs avg stock +1.12% (t +1.7)  $10,904 vs SPY $17,687  DD 18.9% (SPY 18.8%)
  holdout fail follow shorts top5% dn_cross5 bear s10h10st8 2025-04-11..2026-12-07 trades   48  win  22.9%  avg -3.46% (t -6.1) vs avg stock +0.07% (t +0.1)  $10,156 vs SPY $16,813  DD 17.0% (SPY 11.5%)
  beat random twins: tuning 100%, holdout 45%  => does not pass
```

Verdict: nothing passes the real-money bar

Caveats: survivorship (today's index list), short interest is a twice-monthly snapshot with no shares-outstanding, no free per-stock options put/call history, shorts pay 1%/year borrow (hard-to-borrow names cost far more).
