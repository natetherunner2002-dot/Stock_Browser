# VWAP + EMA9 3-minute rule (2026-12-09)

Symbols: SPY, QQQ, AAPL, MSFT, NVDA, AMZN, META, GOOGL, TSLA, AMD, NFLX, AVGO, COIN, PLTR, MU, INTC, BA, JPM, XOM, UBER, SHOP, CRM, ORCL, DIS, BAC, WMT, LLY, COST, UNH, MARA. Tuning 2022-10-03..2025-03-31, holdout 2025-04-01..2026-12-08. $10,000 start each period, slippage 2 bps/side ETFs, 5 bps/side stocks, next-bar-open fills.
96 versions, luck bar t > 3.02. Passed tuning: 0.

| version | tuning $ | SPY $ | DD | trades | avg/trade | gross | t |
|---|---|---|---|---|---|---|---|
| pullback/exit vwap/long+short/skip15/1pd/etfs | 9,773 | 16,044 | 10.9% | 1250 | -0.003% | +0.037% | -0.24 |
| pullback/exit vwap/long+short/open/1pd/etfs | 9,398 | 16,044 | 13.9% | 1250 | -0.009% | +0.031% | -0.77 |
| pullback/exit vwap/long/skip15/1pd/etfs | 9,281 | 16,044 | 11.3% | 1105 | -0.013% | +0.027% | -1.09 |
| pullback/exit vwap/long/open/1pd/etfs | 9,104 | 16,044 | 13.0% | 1108 | -0.016% | +0.024% | -1.42 |
| pullback/exit 2R/long/open/1pd/etfs | 8,962 | 16,044 | 13.9% | 1108 | -0.019% | +0.021% | -2.3 |
| pullback/exit 2R/long/skip15/1pd/etfs | 8,914 | 16,044 | 13.4% | 1105 | -0.021% | +0.019% | -2.46 |
| cross/exit vwap/long+short/open/1pd/etfs | 8,886 | 16,044 | 14.9% | 1130 | -0.020% | +0.020% | -1.83 |
| cross/exit vwap/long/skip15/1pd/etfs | 8,858 | 16,044 | 12.0% | 1026 | -0.023% | +0.017% | -1.99 |
| cross/exit vwap/long/open/1pd/etfs | 8,844 | 16,044 | 12.2% | 1029 | -0.023% | +0.017% | -2.02 |
| cross/exit vwap/long+short/skip15/1pd/etfs | 8,809 | 16,044 | 15.0% | 1128 | -0.022% | +0.018% | -1.96 |
| pullback/exit 2R/long+short/open/1pd/etfs | 8,707 | 16,044 | 17.8% | 1250 | -0.022% | +0.018% | -2.49 |
| pullback/exit 2R/long+short/skip15/1pd/etfs | 8,657 | 16,044 | 18.2% | 1250 | -0.023% | +0.017% | -2.65 |
| cross/exit ema/long+short/open/1pd/etfs | 8,386 | 16,044 | 17.7% | 1130 | -0.031% | +0.009% | -4.16 |
| cross/exit 2R/long+short/open/1pd/etfs | 8,355 | 16,044 | 17.3% | 1130 | -0.032% | +0.009% | -3.63 |
| cross/exit ema/long+short/skip15/1pd/etfs | 8,265 | 16,044 | 18.9% | 1128 | -0.034% | +0.006% | -4.59 |

## Holdout (scored once)

- **best on tuning**: pullback/exit vwap/long+short/skip15/1pd/etfs. Holdout $8,685 vs SPY $13,210, DD 15.5%, 850 trades, avg -0.033%, win 24%, t -2.47. Twins beaten: tuning 100%, holdout 66%. Double slippage: $7,327. With PDT limit (3 per 5 days): $9,412 (255 trades). PASSES: False
- **closest to the reel**: cross/exit ema/long+short/open/3pd/etfs. Holdout $7,220 vs SPY $13,210, DD 28.3%, 1668 trades, avg -0.039%, win 30%, t -6.77. Twins beaten: tuning 58%, holdout 71%. Double slippage: $5,169. With PDT limit (3 per 5 days): $9,937 (251 trades). PASSES: False
