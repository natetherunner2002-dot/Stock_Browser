# Prediction agents: Patrick, Matthew and Clayton

Step 12 of the plan, plus the first part of the review loop (Steps 13–15), running at zero cost.

```
python3 examples/prediction_round.py                    # free mock model, three fictional cases
python3 examples/prediction_round.py --provider ollama  # local Ollama model (OLLAMA_MODEL, default qwen2.5:7b-instruct)
python3 -m unittest discover -s tests                   # tests, no model calls
ANTHROPIC_API_KEY=... python3 examples/prediction_round.py --claude Patrick --allow-spend --case ACME   # paid
```

## Patrick on Claude

`--claude Patrick` puts Patrick on Claude (`claude_provider.py`, model `claude-opus-5-5`, adaptive thinking,
effort `high` by default) while Matthew and Clayton stay on `--provider`. Patrick's reply is constrained to the
prediction, vote or review schema with structured outputs and still goes through the same validation and retry.
His thinking summary is posted to his tower log as a "thought" note just before each prediction, vote and review.

Spending is off unless `--allow-spend` is passed and `ANTHROPIC_API_KEY` is set. Each call is checked against a
per-run cap (`--run-limit`, default $1) and a total cap across runs (`--total-limit`, default $10, summed from
`runs/claude_spend.jsonl`) using its worst case before it is made. One practice case is three calls (predict,
vote, review), usually a few cents each. The GitHub workflow **Patrick with Claude** runs this by hand
(secret `ANTHROPIC_API_KEY`), keeps the spend log in the Actions cache, and sends the round to the live towers.

Set `TOWERS_URL` and `TOWERS_KEY` to send the round to Agent Towers (`--pace 2` spaces the events out).
The GitHub workflow `Prediction agents` runs the tests and sends a mock round to the live towers on each push to this branch.

## Council round: bull, bear and stats vote (new flow)

```
python3 examples/council_round.py                       # free: mock bull/bear, Clayton on stats
python3 examples/council_round.py --claude Patrick --allow-spend --case ACME   # paid, same caps as above
```

`council.py` runs the flow agreed on 2026-12-05:

1. Cameron and Dillon's research goes to all three voters.
2. **Clayton** (neutral stats, `clayton_stats.forecast`) makes his forecast first; it is locked in the ledger.
3. **Taylor** (plain code, no model) proposes a trade: the side the research leans, or Clayton's direction
   when the research is neutral, sized to the most whole shares under the position limit. No direction, no proposal.
4. **Patrick** (bull) argues for the trade and **Matthew** (bear) argues against it. Both are locked before
   either sees the other. Each gives points, admitted risks, assumptions and the probability the trade profits.
5. **The gate.** Each of the three says whether the idea is worth a vote at all. Patrick and Matthew rate their
   confidence in their own analysis (enough reliable information, makes sense) and pass with a reason if it is
   thin; under 50% counts as a pass. Clayton passes whenever his stats abstain (no edge over the no-change
   baseline, or under 55%). Fewer than 2 of 3 confident means no vote and no trade. Each pass and its reason
   is posted to that agent's tower. (`examples/council_round.py` adds a THIN case, one unverified rumor, to show it.)
6. Patrick and Matthew read each other's case and vote yes/no honestly (arguing a side is a role; the vote
   follows the stronger case). Clayton votes yes only when his stats point the trade's way, he isn't abstaining,
   and his probability is at least 55%.
7. 2 of 3 yes passes. Taylor then runs fixed risk checks (`RiskRules`: $200 budget, $100 per trade, 5 trades a
   day, $1 minimum price, 5% stop-loss) and places a simulated paper trade only if every check passes.
8. After the outcome, each voter reviews their own call: Clayton on his forecast, Patrick and Matthew on whether
   their vote (or gate call, when there was no vote) was right, judged on what the trade made or would have made.

Arguments, votes (yes/no with reasons), Taylor's proposal or skip reason, and reviews all appear in the tower logs.
Clayton's plug-in point is `StatsAgent(forecast=fn)`: `fn(public_case)` returns a `PREDICTION_SCHEMA` dict.
The older "everyone predicts, vote for the best" round (`round.py`, `prediction_round.py`) is unchanged.
The GitHub workflow `Council round` runs the tests and sends a free council round to the live towers.

## Clayton on statistics (free)

Clayton runs on plain Python statistics by default (`clayton_stats.py`); no model is called, so his rounds
cost nothing. From the case's daily price history (`price_history_usd`, 60 fictional closes in the practice
cases) he computes daily returns, volatility, a shrunk average return (drift), 5-day momentum, a 20-day
least-squares trend line with its t-statistic, and 5/20-day moving averages. The three signals are averaged
into one expected return. He then replays the same method day by day over his history (each day forecast only
from the days before it) and compares its average miss with the **no-change baseline** that always predicts 0%.
If he has not beaten the baseline he shrinks to it and abstains; 5% lower error earns full trust. His
probability is what a normal distribution with that expected return and the measured volatility gives for the
direction, so it is honest about noise (usually 40 to 60%). He trades only at 55% or more and only after beating
the baseline.

He votes for the other call that is most plausible under his own distribution (penalizing probabilities the
prices do not support), and reviews his own call by how many standard deviations the outcome was from his
forecast. Before each prediction his tower gets a note with the numbers.

`--explain-clayton --allow-spend` adds a 2 to 3 sentence plain-language note written by `claude-haiku-5-5`
($0.10 / $0.50 per million tokens, about $0.0002 a case). It never changes the forecast, shares Patrick's spend
caps and log, and is skipped if it fails. `--clayton provider` puts Clayton back on `--provider` (mock or ollama).
The workflow **Clayton stats** runs the tests and a free round to the live towers on each push to
`claude/clayton-stats`, and by hand with an optional `explain` switch (off by default).

## What happens in a round (`predictors/round.py`)

1. **Research.** Cameron's and Dillon's reports go to the three predictors (blue windows).
2. **Independent predictions.** Each agent sees only the public case (research, prior closes, benchmark; never the outcome) and returns structured JSON: ticker, horizon, direction, price forecast, expected % return, probability, excess return vs the benchmark, supporting and contradicting evidence, assumptions, invalidation conditions, and buy, sell or abstain. Each prediction is validated and written to the ledger with a timestamp as soon as it is made (amber windows).
3. **Reconciliation.** Agreement, disagreement and probability spread are computed and recorded.
4. **Votes.** Each agent sees the other two locked predictions and votes for the stronger one (never itself). Drew's `taylor_votes.tally_votes` counts them.
5. **Taylor.** Follows the winner, or breaks a tie by taking the most probable non-abstaining call. If the winning call abstains, no trade. Trades are simulated: 1 share at the last close, no broker.
6. **Outcome.** Read from the case only after the trade is recorded. P&L closes Taylor's light green or red.
7. **Reviews.** Each agent reviews its own locked prediction against the outcome: one failure category (Step 14), assumptions that held or failed, whether its probability was justified, an improvement hypothesis and an experiment to test it. Scores (direction, $ error, Brier) are stored with each review.

## Pieces

| File | What it does |
| --- | --- |
| `schema.py` | JSON Schemas for prediction, vote and review, and a standard-library validator. The same schemas can be handed to any model with structured output. |
| `providers.py` | The model interface. `MockProvider` (free, deterministic, reasons from what the agent may see with simple rules per agent) and `OllamaProvider` (local). Claude lives in `claude_provider.py`. |
| `agents.py` | The three personas (Patrick: evidence and events; Matthew: alternative hypotheses and downside; Clayton: price data vs benchmark) and the ask, validate, retry-once loop with consistency checks. |
| `ledger.py` | Append-only, hash-chained JSONL record. Editing an earlier prediction breaks `verify()`. Default file `runs/ledger.jsonl` (git-ignored). |
| `cases.py` | Fictional practice cases: ACME (Drew's fixture, +$3), ELM (delay, short wins), ORIN (mixed news, short loses). |
| `claude_provider.py` | `ClaudeProvider` (paid, spend caps, thinking notes) and `RoutedProvider` (some agents on one provider, the rest on another). |
| `clayton_stats.py` | Clayton's price statistics, walk-forward test against the no-change baseline, vote and review rules, and the optional Haiku explainer. |
| `towers.py` | Sends events to Agent Towers in order and reports how many were accepted. |

The mock results are scripted reasoning on fictional cases. They show the pipeline works; they say nothing about predictive skill.

## Not done yet

- Peer review of each other's reviews, the proposed vs validated lesson stores, calibration statistics and champion vs challenger (Steps 13, 16, 17).
- Real research input (Drew's Cameron and Dillon still use fixtures) and historical cases with hidden outcomes.
- Claude for Matthew (same flag: `--claude Matthew`), and real cases instead of fictional ones.
- Real price history for Clayton (e.g. Alpaca's free market data) instead of the fictional 60-day series.

## Real prices from Alpaca (read-only)

`market_data.py` pulls real daily closes from Alpaca's free market data API with paper-account keys
(`ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`). It places no orders.

```
python3 examples/alpaca_prices.py                                   # keys check + Clayton's next-session call
python3 examples/council_round.py --source alpaca --tickers AAPL,MSFT
python3 examples/prediction_round.py --source alpaca                # default AAPL,MSFT,NVDA,AMZN,GOOGL
```

Rounds use replay cases: the agents decide at the second-to-last session's close with the 60 closes up to
then, and are scored on the last close, which has already happened and stays hidden until the calls are locked.
Benchmark is SPY. Real cases have no research yet (Cameron and Dillon are not wired to real sources), so the
mock bull and bear usually pass at the gate and Clayton's stats carry the call. Feed `iex` is the default;
`--feed sip` uses all US exchanges. The GitHub workflow **Real prices (Alpaca)** runs all this for free.

`--scan sp500|nasdaq100|both --top 10` looks at every stock in the index (S&P 500 list in `data/sp500.txt`,
refresh with `python3 -m predictors.market_data --refresh-sp500`) and keeps the most promising by
`scan_score`: a confident Clayton counts most, then the amount and one-sidedness of single-stock news.
`--news` has Dillon (`dillon_news.py`, Drew's agent) attach real Benzinga headlines from Alpaca's free news
feed, only those published before the decision close, skipping market wraps that name more than 3 tickers.
