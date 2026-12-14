# Multi-strategy books: verdict (2026-12-13)

- 7,840 books (gap-and-go, breakout, momentum, dip, hedged versions, regime-switched versions; idle cash or SPY;
  overlays none / volatility target 10% or 15% / regime off-switch / drawdown brake) on tuning 2022-10..2025-04.
- 824 passed tuning; 12 also passed holdout 2025-04..2026-12 (all "vol15+brake").
- The 12 frozen books re-tested on 2017-01..2022-10 (never used to pick them): ALL 12 FAILED, $12.5k-$15.7k vs
  SPY $21.3k, drawdowns 12-19%, and most did no better than random-stock twins. The holdout passes were luck from
  looking 824 times. Nothing here goes live.
- Robust per-regime facts (10 years, regime_study): gap-and-go loses badly in crashes (-14% vs avg stock, 21 trades)
  and in jumpy bulls; breakouts lag the average stock in bear, choppy-volatile and recovery markets; gap-and-go is
  best in recoveries and calm bulls. Agents now read these numbers each round (predictors/regimes.py).
