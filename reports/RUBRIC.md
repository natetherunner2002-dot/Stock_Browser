# Agent report card rubric (v2, 2026-12-12; v1 fixed 2026-12-05)

One grading scale for every agent, kept the same week to week so grades can be compared.
If the rubric ever changes, bump the version (v2, ...) and say so in that week's report.
Code: `reports/report_card.py` (free, plain Python). Data: the towers history
(`history.json` on the `towers-history` branch).

## Scale
Each metric scores 0 to 100. An agent's score is the weighted average of its metrics
(metrics that can't be measured yet are left out and the weights spread over the rest).

| Letter | Score |
|---|---|
| A | 90+ |
| B | 80–89 |
| C | 70–79 |
| D | 60–69 (about what a coin flip earns) |
| F | below 60 |
| I | incomplete: too little real data, or the agent is still on placeholder logic |

Minimum data for a letter: predictors 20 graded calls a week, researchers 20 items,
Taylor 10 decisions including at least 5 closed trades.

## What counts
- Only rounds on real tickers with real prices are graded.
- Practice rounds (fictional tickers ACME, ELM, ORIN, THIN, or mock research) are shown
  in a separate "practice" column and never affect a grade.
- Agents still running placeholder logic get "I" with their score shown.

## Predictors: Patrick (bull), Matthew (bear), Clayton (stats)
| Metric | Weight | How it's measured | Score |
|---|---|---|---|
| Accuracy | 40 | Share of reviewed calls that were right (vote verdict if they voted, else direction). Flat/abstain calls with no vote aren't graded. | 50% → 60, 60% → 75, 70%+ → 90+ |
| Calibration | 20 | Brier score of stated confidence (bull/bear: chance the trade profits) | 0 → 100, 0.125 → 80, 0.25 → 60 |
| Pass discipline | 15 | Hit rate when voting minus hit rate when passing | 0 → 70, +20 pts → 90 |
| Magnitude | 15 | Price-target miss divided by the miss of a "no change" guess (last close), summed over rounds with a known close (v2) | no better than no change → 60, 10% smaller → 90, 10% bigger → 30 |
| Cost | 10 | Paid model spend per call | free 100, ≤1¢ 90, ≤5¢ 75, ≤25¢ 60, more 40 |

## Researchers: Cameron (X), Dillon (news)
| Metric | Weight | How it's measured |
|---|---|---|
| Lean accuracy | 35 | Rounds where the research lean (positive/negative) matched the real move |
| Sourcing | 30 | Share of items with a real source link |
| Uncertainty | 15 | Share of items that state their uncertainty |
| Coverage | 10 | Share of trade rounds the agent contributed to |
| Cost | 10 | Spend per item (same scale as above) |

## Manager: Taylor
| Metric | Weight | How it's measured |
|---|---|---|
| P&L | 35 | Profit on money put in: 0% → 70, +1% → 80, +3% → 100, −1% → 60 |
| Win rate | 25 | Share of closed trades that won (same scale as accuracy) |
| Rules | 25 | Decisions with no risk-rule breach ($100/trade etc.) |
| Skip quality | 15 | Skipped trades that would have lost |

## Changes
- **v2 (2026-12-12, Nate approved):** Magnitude is scored against a "no change" guess instead of fixed % bands.
  v1's bands (1% miss → 80) couldn't be reached on single-day moves of the volatile stocks the scan picks, where
  even a perfect "no change" guess misses ~3%; v2 asks only whether the target beats that naive guess.
  Nothing else changed. Grades before Dec 12 were on v1.
