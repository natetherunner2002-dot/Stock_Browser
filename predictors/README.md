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
| `towers.py` | Sends events to Agent Towers in order and reports how many were accepted. |

The mock results are scripted reasoning on fictional cases. They show the pipeline works; they say nothing about predictive skill.

## Not done yet

- Peer review of each other's reviews, the proposed vs validated lesson stores, calibration statistics and champion vs challenger (Steps 13, 16, 17).
- Real research input (Drew's Cameron and Dillon still use fixtures) and historical cases with hidden outcomes.
- Claude for Matthew and Clayton (same flag: `--claude Matthew`), and real cases instead of fictional ones.
