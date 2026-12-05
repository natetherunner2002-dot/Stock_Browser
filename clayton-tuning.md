# Clayton tuning: walk-forward test on real closes

514 stocks (S&P 500 + Nasdaq-100), decision days 2023-08-25 to 2026-12-03, Alpaca sip feed.
Development (settings chosen here): before 2025-11-28, 49212 stock-days. Holdout (untouched until scored): from 2025-11-28, 26139 stock-days.

## Price target miss (% of price, next close)

| Forecast | Holdout MAE | vs no-change | Median miss | Direction right (calls) | Dev MAE | Dev vs no-change |
|---|---|---|---|---|---|---|
| No change (baseline) | 1.709% | +0.00% | 1.151% | no calls | 1.366% | +0.00% |
| Always up 0.08% (market drift) | 1.708% | +0.01% | 1.153% | 51.2% (26055) | 1.364% | +0.13% |
| Clayton v1, before (60 closes, trust gate) | 1.711% | -0.13% | 1.152% | 48.1% (6503) | 1.368% | -0.09% |
| v1 raw signals, no gate | 1.724% | -0.90% | 1.166% | 49.8% (26055) | 1.378% | -0.87% |
| v1 raw signals x 0 (shrunk) | 1.709% | +0.00% | 1.151% | no calls | 1.366% | +0.00% |
| 1-year average return x 0.4 | 1.709% | -0.02% | 1.153% | 50.6% (26053) | 1.366% | +0.05% |
| Next-day reversal (0.02 x yesterday) | 1.708% | +0.01% | 1.149% | 50.6% (25978) | 1.366% | +0.02% |
| Clayton v2, after (fitted on development) | 1.709% | -0.06% | 1.155% | 51.1% (26055) | 1.363% | +0.24% |

## Range (volatility estimate)

A good estimate covers about 50% and 80% of next-day moves with its 50%/80% ranges; lower log score is better.

| Estimate | Holdout log score | 50% range covers | 80% range covers | Dev log score |
|---|---|---|---|---|
| sd20 | 1.438 | 54.1% | 80.2% | 1.238 |
| sd60 | 1.419 | 55.3% | 81.9% | 1.177 |
| sd250 | 1.396 | 55.3% | 81.9% | 1.138 |
| ewma | 1.414 | 55.0% | 81.7% | 1.180 |
| blend | 1.392 | 55.6% | 82.5% | 1.137 |

## When to call a direction

Clayton v1 called buy/sell on 99 holdout stock-days, right 47.5% (dev: 145 calls, 48.3%).

Clayton v2 calls when |expected| / volatility >= 0.1 (the development threshold with the best hit rate that still calls at least 5% of days).

Clayton v2: call only when |expected| / volatility > z

| z | Holdout calls | share of days | right | share of those days that went up | Dev calls | Dev right |
|---|---|---|---|---|---|---|
| 0 | 26055 | 99.7% | 51.1% | 51.2% | 48992 | 52.0% |
| 0.05 | 12152 | 46.5% | 52.0% | 52.0% | 21544 | 53.8% |
| 0.08 | 4319 | 16.5% | 51.9% | 51.9% | 7906 | 57.4% |
| 0.1 | 1634 | 6.3% | 54.5% | 54.5% | 3533 | 59.3% |
| 0.11 | 939 | 3.6% | 54.8% | 54.8% | 2313 | 60.4% |
| 0.12 | 523 | 2.0% | 57.4% | 57.4% | 1475 | 59.2% |
| 0.13 | 299 | 1.1% | 62.2% | 62.2% | 942 | 59.6% |
| 0.15 | 93 | 0.4% | 67.7% | 67.7% | 380 | 51.3% |
| 0.2 | 6 | 0.0% | 100.0% | 100.0% | 48 | 31.2% |

v1 raw signals: call only when |expected| / volatility > z

| z | Holdout calls | share of days | right | share of those days that went up | Dev calls | Dev right |
|---|---|---|---|---|---|---|
| 0 | 26055 | 99.7% | 49.8% | 51.2% | 48992 | 49.9% |
| 0.05 | 15801 | 60.4% | 50.0% | 51.0% | 29243 | 49.3% |
| 0.08 | 11042 | 42.2% | 49.5% | 50.4% | 20168 | 49.4% |
| 0.1 | 8349 | 31.9% | 49.4% | 50.7% | 15286 | 49.1% |
| 0.11 | 7254 | 27.8% | 49.0% | 50.7% | 13189 | 48.8% |
| 0.12 | 6254 | 23.9% | 48.9% | 50.5% | 11235 | 48.8% |
| 0.13 | 5318 | 20.3% | 48.3% | 50.6% | 9537 | 48.8% |
| 0.15 | 3782 | 14.5% | 47.8% | 50.6% | 6623 | 48.6% |
| 0.2 | 1405 | 5.4% | 46.4% | 49.3% | 2270 | 47.9% |

## Settings chosen on development data

```
{
 "k_const": 0.08,
 "k_raw": 0,
 "k_rev": 0.02,
 "k_drift": 0.4,
 "k_lad": 1.0,
 "lad_beta": [
  0.0476563512040196,
  -0.014005344396624653,
  0.017998792997083592,
  -0.007436533785779252,
  -0.02229506341854536,
  0.23414746971542894,
  -0.09675422334140546,
  -0.010151926632273045,
  -0.08841164113024978
 ],
 "lad_features": [
  "intercept",
  "r1",
  "m5",
  "m20",
  "m60",
  "m250",
  "trend",
  "spy_r1",
  "spy_m5"
 ],
 "best_vol": "blend"
}
```

## Saved model (predictors/data/clayton_model.json)

```
{
 "version": 2,
 "fitted": "2023-08-25 to 2025-11-25 (development), 512 stocks",
 "features": [
  "r1",
  "m5",
  "m20",
  "m60",
  "m250",
  "trend",
  "spy_r1",
  "spy_m5"
 ],
 "weights": {
  "intercept": 0.0476563512040196,
  "r1": -0.014005344396624653,
  "m5": 0.017998792997083592,
  "m20": -0.007436533785779252,
  "m60": -0.02229506341854536,
  "m250": 0.23414746971542894,
  "trend": -0.09675422334140546,
  "spy_r1": -0.010151926632273045,
  "spy_m5": -0.08841164113024978
 },
 "volatility": "blend",
 "z_call": 0.1,
 "holdout": {
  "from": "2025-11-28",
  "to": "2026-12-03",
  "stock_days": 26139,
  "mae_pct": 1.709,
  "no_change_mae_pct": 1.709,
  "vs_no_change_pct": -0.06,
  "calls": 1634,
  "call_hit_rate": 0.545
 }
}
```
