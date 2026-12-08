# Backtest: Nate's agents on 3.2 years of real prices

Data: 514 stocks (S&P 500 + Nasdaq-100, sip feed, fetched 2026-12-07), test window 2023-09-27 to 2026-12-07 (801 trading days). Start $12,000.

## The answer

- **Main: Clayton's calls, both sides, 5 bp slippage**: 1675 trades, $4,633 at the end (-61.4%) vs SPY $21,062 (+75.5%); max drawdown -68.0% (SPY -18.8%); avg trade -0.152% after costs, win rate 47%. Real-money bar: **not passed**.
- **Long only (shorts are not approved yet)**: 1641 trades, $4,538 at the end (-62.2%) vs SPY $21,062 (+75.5%); max drawdown -68.2% (SPY -18.8%); avg trade -0.159% after costs, win rate 47%. Real-money bar: **not passed**.
- **Main + lessons loop (learns 'avoid' rules from its own earlier losses)**: 1657 trades, $4,743 at the end (-60.5%) vs SPY $21,062 (+75.5%); max drawdown -67.2% (SPY -18.8%); avg trade -0.150% after costs, win rate 47%. Real-money bar: **not passed**.
- **Long only + lessons loop**: 1623 trades, $4,646 at the end (-61.3%) vs SPY $21,062 (+75.5%); max drawdown -67.4% (SPY -18.8%); avg trade -0.157% after costs, win rate 47%. Real-money bar: **not passed**.
- **Main with zero slippage (best case)**: 1675 trades, $8,151 at the end (-32.1%) vs SPY $21,062 (+75.5%); max drawdown -46.7% (SPY -18.8%); avg trade -0.054% after costs, win rate 50%. Real-money bar: **not passed**.
- **Main with 15 bp slippage (worse fills)**: 1675 trades, $1,451 at the end (-87.9%) vs SPY $21,062 (+75.5%); max drawdown -89.0% (SPY -18.8%); avg trade -0.349% after costs, win rate 40%. Real-money bar: **not passed**.
- **Main, only the single strongest call a day**: 622 trades, $6,269 at the end (-47.8%) vs SPY $21,062 (+75.5%); max drawdown -59.3% (SPY -18.8%); avg trade -0.080% after costs, win rate 50%. Real-money bar: **not passed**.

## Real-money bar (main run)

- PASS: at least 50 trades (1675)
- FAIL: beats SPY after all costs ($4,633 vs $21,062)
- FAIL: max drawdown under 10% (-68.0%)

## Main run by year

| Year | Trades | Avg trade | Agents | SPY |
|---|---|---|---|---|
| 2023 | 108 | +0.023% | +0.4% | +12.0% |
| 2024 | 660 | -0.110% | -23.6% | +24.9% |
| 2025 | 456 | -0.154% | -23.0% | +17.7% |
| 2026 | 451 | -0.254% | -34.6% | +6.6% |

By side: BUY 1641 trades, avg -0.159%, win 47%; SELL 34 trades, avg +0.180%, win 47%
Stops hit: 48. AI bill over the test: $400. Sharpe -1.57 (SPY 1.20). Average trade t-statistic -3.18 (about 2 or more would mean the edge is unlikely to be luck).

## Mistakes: what the losing trades had in common (main run)

| Pattern | Trades | Avg after costs | Win rate | t |
|---|---|---|---|---|
| very volatile stocks (daily volatility over 3%) | 327 | -0.184% | 46% | -1.1 |
| buys | 1641 | -0.159% | 47% | -3.3 |
| trades where the stock opened 1%+ against us | 148 | -0.017% | 55% | -0.1 |
| going against a stock that moved 8%+ the other way in 5 days | 389 | -0.007% | 49% | -0.1 |
| days after the S&P 500 fell 1%+ | 229 | +0.042% | 53% | 0.3 |
| trades where the stock had already opened 1%+ in our direction | 188 | +0.047% | 43% | 0.2 |
| days after the S&P 500 rose 1%+ | 175 | +0.089% | 59% | 0.6 |
| short sales | 34 | +0.180% | 47% | 0.9 |

Worst trades:

- 2023-10-05 BUY AES: -5.05% (stop), opened -0.44% in our favour, 5-day move -18.8% our way
- 2023-11-01 BUY TPR: -5.05% (stop), opened -0.35% in our favour, 5-day move -1.3% our way
- 2024-01-24 BUY ECHO: -5.05% (stop), opened +0.93% in our favour, 5-day move -14.4% our way
- 2024-01-25 BUY ECHO: -5.05% (stop), opened +0.00% in our favour, 5-day move -17.3% our way
- 2024-06-06 BUY VST: -5.05% (stop), opened -0.86% in our favour, 5-day move -11.9% our way
- 2024-06-13 BUY MSTR: -5.05% (stop), opened -2.52% in our favour, 5-day move -5.5% our way
- 2024-06-17 BUY MSTR: -5.05% (stop), opened +0.29% in our favour, 5-day move -6.5% our way
- 2024-08-01 BUY BE: -5.05% (stop), opened +0.37% in our favour, 5-day move -6.7% our way

## Lessons loop (walk-forward: each quarter only uses trades that had already closed)

- 2023-09-27: no lessons yet
- 2023-10-02: no lessons yet
- 2024-01-02: no lessons yet
- 2024-04-01: no lessons yet
- 2024-07-01: spy_drop
- 2024-10-01: no lessons yet
- 2025-01-02: no lessons yet
- 2025-04-01: no lessons yet
- 2025-07-01: no lessons yet
- 2025-10-01: no lessons yet
- 2026-01-02: no lessons yet
- 2026-04-01: no lessons yet
- 2026-07-01: no lessons yet
- 2026-10-01: no lessons yet

Lessons it would carry forward now:

- none clear enough (needs 30+ trades, t <= -1.5, losing in both halves)

## Walk-forward fits of Clayton (main run)

- from 2023-09-27: trained on 2022-09-28..2023-09-25 (40081 samples), shrink 1, call threshold 0.08
- from 2023-10-02: trained on 2022-09-28..2023-09-28 (40571 samples), shrink 1, call threshold 0.08
- from 2024-01-02: trained on 2022-09-28..2023-12-28 (51160 samples), shrink 1, call threshold 0.08
- from 2024-04-01: trained on 2022-09-28..2024-03-27 (61453 samples), shrink 1, call threshold 0.1
- from 2024-07-01: trained on 2022-09-28..2024-06-27 (71978 samples), shrink 1, call threshold 0.08
- from 2024-10-01: trained on 2022-09-28..2024-09-27 (82780 samples), shrink 1, call threshold 0.08
- from 2025-01-02: trained on 2022-09-28..2024-12-30 (93531 samples), shrink 1, call threshold 0.08
- from 2025-04-01: trained on 2022-09-28..2025-03-28 (103638 samples), shrink 1, call threshold 0.08
- from 2025-07-01: trained on 2022-09-28..2025-06-27 (114224 samples), shrink 1, call threshold 0.1
- from 2025-10-01: trained on 2022-09-28..2025-09-29 (125094 samples), shrink 1, call threshold 0.1
- from 2026-01-02: trained on 2022-09-28..2025-12-30 (135979 samples), shrink 1, call threshold 0.08
- from 2026-04-01: trained on 2022-09-28..2026-03-30 (146324 samples), shrink 1, call threshold 0.1
- from 2026-07-01: trained on 2022-09-28..2026-06-29 (156922 samples), shrink 1, call threshold 0.1
- from 2026-10-01: trained on 2022-09-28..2026-09-29 (168035 samples), shrink 1, call threshold 0.08

## What this does and does not test

- Replayed: Clayton (re-fitted each quarter on past data only), the scan, Taylor's side and stop rules, fills at the next open, exit at the close, slippage, fees, and the AI bill per day.
- Not replayed: Patrick, Matthew and Cameron (paid language models). They also know what happened on most of these days from their training, so replaying them here would leak the answers.
- Live, the bull/bear gate blocks trades when there is no news, so the live system trades far less often than this replay. This measures the edge of the price signal the council is voting on.
- The stock list is today's index members, which flatters buys (companies that fell out are missing).
- Each trade uses a third of the account (no leverage). Under $25k, US pattern-day-trader rules allow only 3 day trades per 5 business days in a margin account; a cash account avoids that but can only reuse settled cash (T+1).
