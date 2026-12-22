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
5b. **The debate** (added 2026-12-07; `debate_turns`, 0-3, default 3 in `council_round.py` and `daily_round.py`,
   0 in `run_council_round` itself). Only when the idea goes to a vote. Matthew rebuts Patrick's case, Patrick
   answers, Matthew gets the final word; each reply is about 120 words, may only use facts already in the case,
   and ends with updated odds and whether the other side changed their mind. Clayton referees for free (plain
   code, no model): before and after, a note saying whether his numbers back Patrick's side, Matthew's side, or
   neither. Each turn is a `debate` note on the speaker's tower ("Matthew → Patrick, rebuttal (1/3): …"), the
   referee notes are `referee` notes on Clayton's tower, and the transcript is in the ledger, the pending and
   settled records (`debate`), and the ballot prompts. Model calls: Patrick 1, Matthew 2 per voted stock, on
   whatever provider each agent already uses (Matthew on the free mock now, Drew's OpenAI provider when it is
   routed to `Matthew`), so the existing spend caps cover them. A reply that fails validation twice ends the
   debate early and the vote goes ahead. `--debate-turns 0` turns it off.
6. Patrick and Matthew read each other's case (and the debate) and vote yes/no honestly (arguing a side is a role; the vote
   follows the stronger case). Clayton votes yes only when his stats point the trade's way, he isn't abstaining,
   and his probability is at least 55%.
7. 2 of 3 yes passes. Taylor then runs fixed risk checks (`RiskRules`: $200 budget, $100 per trade, 5 trades a
   day, $1 minimum price, 5% stop-loss) and places a simulated paper trade only if every check passes.
   **When agents are failing** (`predictors/coach.py`, added 2026-12-21) they ask for help, and Claude makes the final
   call. Failing means a weekly grade of D or F, 4 of the last 5 calls wrong, or (for the whole team) last 10 closed
   trades that add up to a loss. The question goes to whoever can check it, in the chat, before the debate and vote.
   After the vote Claude (Opus 5.6) says go or no go: no go stops any trade, and go on a failed vote buys only the $50
   starter. Risk checks still apply. About $0.03 a call, at most $1.50 a week; if he can't be reached the vote stands.
   Each call is scored at settle time next to what the team would have done (`ruling` in the record).
   `CLAUDE_COACH=off` turns it off.
8. After the outcome, each voter reviews their own call: Clayton on his forecast, Patrick and Matthew on whether
   their vote (or gate call, when there was no vote) was right, judged on what the trade made or would have made.

Arguments, votes (yes/no with reasons), Taylor's proposal or skip reason, and reviews all appear in the tower logs.
Clayton's plug-in point is `StatsAgent(forecast=fn)`: `fn(public_case)` returns a `PREDICTION_SCHEMA` dict.
The older "everyone predicts, vote for the best" round (`round.py`, `prediction_round.py`) is unchanged.
The GitHub workflow `Council round` runs the tests and sends a free council round to the live towers.

## Clayton on statistics (free)

Clayton runs on plain Python statistics by default (`clayton_stats.py`); no model is called, so his rounds
cost nothing. **Version 2** (2026-12-05) uses a small model fitted once on years of real closes
(`data/clayton_model.json`): his expected return is a weighted sum of yesterday's move, the 5/20/60/250-day
average moves, the 20-day trend line, and SPY's last 1 and 5 days, all in units of the stock's 60-day
volatility. He gives 50% and 80% ranges for the next close from a volatility that blends the last year with a
fast moving average. He calls buy or sell only when the expected return is at least `z_call` (0.1) volatilities
from zero, and only with a year of closes (251+); otherwise he abstains. In the council, his call is what
counts: a buy/sell call passes the gate and is a yes for a trade on the same side (no extra 55% bar). His probability is what a normal
distribution gives for the scored direction band, so it is honest about noise (usually 40 to 55%).

How it was chosen (`clayton_tuning.py`, workflow **Clayton tuning**): about 75,000 stock-days from 514 S&P 500
and Nasdaq-100 stocks (Alpaca, Aug 2023 to Dec 2026). Each forecast sees only closes up to its decision day.
Every setting was picked on the older two thirds; the newest year was scored once at the end:

| Holdout year (Nov 2025 to Dec 2026) | Avg target miss | Buy/sell calls right |
|---|---|---|
| No change | 1.709% | (no calls) |
| Clayton v1 (momentum/trend/drift, 60 closes) | 1.711% | 47.5% of 99 |
| Clayton v2 | 1.709% | 54.5% of 1,634 |

On one day, prices alone cannot beat "no change" on the size of the miss: the typical stock moves about 1.7%
a day and nothing in the price history foresees it. What v2 fixes is the direction calls (v1's were worse than a
coin) and honest ranges. Re-run the tuning workflow now and then; `python3 examples/tune_clayton.py
history.json.gz --save-model predictors/data/clayton_model.json` refits. Version 1 is kept in `clayton_v1.py`
for comparison only.

He votes for the other call that is most plausible under his own distribution (penalizing probabilities the
prices do not support), and reviews his own call by how many standard deviations the outcome was from his
forecast. Before each prediction his tower gets a note with the numbers.

`--explain-clayton --allow-spend` adds a 2 to 3 sentence plain-language note written by `claude-haiku-5-5`
($0.10 / $0.50 per million tokens, about $0.0002 a case). It never changes the forecast, shares Patrick's spend
caps and log, and is skipped if it fails. `--clayton provider` puts Clayton back on `--provider` (mock or ollama).
The workflow **Clayton stats** runs the tests and a free round to the live towers on each push to
`claude/clayton-stats`, and by hand with an optional `explain` switch (off by default).

## Taylor's Alpaca Paper pilot

Use the paper account keys in `ALPACA_PAPER_KEY_ID` and `ALPACA_PAPER_SECRET_KEY`. The script uses
Alpaca's paper endpoint exclusively. Select a same-day pending JSON from `daily-rounds:pending/`
with two yes votes and passing Taylor risk checks. Keep a copy of the JSON until the position is closed.

```powershell
python examples/taylor_paper.py account
python examples/taylor_paper.py preview ROUND.json
python examples/taylor_paper.py enter ROUND.json
python examples/taylor_paper.py status ROUND.json
python examples/taylor_paper.py exit ROUND.json
```

The entry is a day buy limit at the reference price, capped at $100 or Taylor's lower approved cap.
An order may go unfilled. Check its status before the close and cancel any open remainder in Alpaca
before exiting a partial fill. Exit submits a regular-hours market sell for the exact verified filled
quantity, and status reports whether it filled. The pilot has manual exits and no broker-side stop.
The internal simulator's P&L is separate from Alpaca's fills.

The automatic pilot is in `.github/workflows/taylor-paper-auto.yml`. After it is on the default
branch, it previews by default. Keep `TAYLOR_PAPER_AUTO` disabled until a supervised round trip
has verified the fractional broker stop and exit on this account. The pilot allows one long entry
per session and uses the existing paper keys if dedicated keys are absent. It gives the limit entry
a short fill window, cancels the remainder, protects the confirmed quantity with a day sell stop,
and starts exit reconciliation 25 minutes before Alpaca's session close. Stop rejection triggers an
emergency exit attempt. A late or failed GitHub run can still require manual intervention in Alpaca.
Confirmed broker results go to Taylor's tower and to the settled outcome seen by the review agents.

## Learning from mistakes (`predictors/lessons.py`, free)

Enable the paper learning pilot with `examples/daily_round.py --paper-learning`. Both agents see
their recent backing rate and aim for about half of opportunities while keeping independent
probabilities. The confidence gate remains logged and ballots can be recorded on low-confidence
proposals. Taylor's paper risk checks still apply. The report shows opportunities, yes ballots,
and settled ballot accuracy separately.

On a paid daily run with Cameron, Patrick, and Matthew enabled, a confirmed Alpaca Paper exit
can trigger one post-trade review per invocation. Taylor passes broker fills and P&L to Cameron,
whose linked observations are reviewed independently by both debaters. Evidence and reviews
are saved individually so an interrupted review can resume. The ordinary simulated score stays
separate. Broker reviews feed the existing repeated-evidence lesson builder.

Every daily run rebuilds a shared, versioned lessons memory from all settled real rounds and the agents' own
post-trade reviews (no model calls). It lives on the `daily-rounds` branch as `lessons.json`, with every change
and the numbers behind it in `lessons_log.jsonl`.

- **Patrick** reads up to 3 live lessons at the end of his argue prompt (about 100-200 extra tokens): repeated
  mistakes from his reviews (overlooked information, already priced in, failed assumption, each with his own latest
  suggestion) and a calibration lesson when his stated odds and the real win rate drift apart by 15+ points.
- **Cameron** reads his in Grok's instructions, e.g. when rounds led by mostly-speculation research kept losing.
- **Clayton** learns in numbers: his buy/sell threshold (z_call) is re-tuned walk-forward on his live record
  (needs 40+ real rounds; one step of 0.05 at a time, between 0.05 and 0.40, at most once a week, and only when
  the newest third of rounds, unseen by the choice, agrees).
- **Matthew** reads his own active lessons before forming his independent case when a daily run selects
  `--matthew openai`. His settled-round reviews contribute to his future lessons. **Dillon and Taylor** keep
  their display-only lessons.

Matthew's paid calls reserve their estimated maximum cost in the shared `matthew-budget` branch
before generation. Each GitHub run, including its retries, has a $0.50 ceiling. All runs share a
$1.50 allowance per New York calendar day. The ledger counts reservations even when a request later
fails. A workflow needs a repository-scoped `MATTHEW_BUDGET_TOKEN` with Contents write access
(GitHub Actions uses its job token). Matthew stops if the reservation cannot be confirmed.
- Guards: a lesson needs 3+ cases on 2+ different days; evidence fades with a 14-day half-life and a faded lesson
  retires; practice tickers and mock agents never count; each round records the lessons version it used.
- Visible: a "lessons" note on each tower every morning, `lessons` in `days/<date>.json`, and
  `reports/report_card.py --lessons lessons.json` adds a Learning section (weekly trend, live lessons, changes).

## All-day market watch (`predictors/intraday.py`, `examples/intraday_watch.py`)

Every 15 minutes in market hours (workflow "All-day market watch"), two free triggers decide whether the
paid agents are worth waking:

| Trigger | Who | Fires when | Cost |
|---|---|---|---|
| Unusual move | Clayton (Python) | today's move is 3+ times the stock's normal daily swing (20-day sd) and 2.5%+ | free (Alpaca snapshots) |
| Breaking news | Dillon's feed (Alpaca/Benzinga) | a single-stock headline with a big-news word (earnings, guidance, FDA, merger, downgrade, CEO, ...) and the stock moving 1.5+ swings or 1.5% | free |

The best trigger that has not had a round today (morning picks count) gets the full council at today's
price: Cameron on X, Patrick, Matthew, the debate, the vote, Taylor's rules. At most 1 per run and 4 a day.

Money: `--daily-cap` (default $1.50) covers every paid call of the day, the 7:07 AM round included
(read from costs.json). A round starts only if its worst case (Grok $0.15 + Claude $0.30) still fits, and
Claude's and Grok's caps are cut to what is left. Month cap $35. Typical round: about $0.20-0.30.

Trades stay simulated (status `pending_simulated`, which Taylor's Alpaca Paper pilot skips) until
`--paper-eligible` is turned on, once Matthew runs on Drew's real model here. The 6:15 PM run scores the
day's rounds on the close, filled at the price they were decided at.

Why not wake on Clayton's buy calls? On the last six months of closes his surest "up" calls (z >= 0.15) were
followed by below-average days (-0.58% next day, 32% up; all stocks averaged +0.16%). Big moves have no
reliable direction either, but they are where the next day's swings are largest, so judgment can pay there.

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
| `clayton_stats.py` | Clayton's price model (v2), ranges, call rule, vote and review rules, and the optional Haiku explainer. |
| `clayton_tuning.py` | Walk-forward tuning test on real closes (development/holdout by date); writes `data/clayton_model.json`. |
| `clayton_v1.py` | Clayton version 1, frozen, for before/after comparison only. |
| `towers.py` | Sends events to Agent Towers in order and reports how many were accepted. |

The mock results are scripted reasoning on fictional cases. They show the pipeline works; they say nothing about predictive skill.

## Not done yet

- Peer review of each other's reviews, the proposed vs validated lesson stores, calibration statistics and champion vs challenger (Steps 13, 16, 17).
- Real research input (Drew's Cameron and Dillon still use fixtures) and historical cases with hidden outcomes.
- Claude for Matthew (same flag: `--claude Matthew`), and real cases instead of fictional ones.

## Real prices from Alpaca (read-only)

`market_data.py` pulls real daily closes from Alpaca's free market data API with paper-account keys
(`ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`). It places no orders.

```
python3 examples/alpaca_prices.py                                   # keys check + Clayton's next-session call
python3 examples/council_round.py --source alpaca --tickers AAPL,MSFT
python3 examples/prediction_round.py --source alpaca                # default AAPL,MSFT,NVDA,AMZN,GOOGL
```

Rounds use replay cases: the agents decide at the second-to-last session's close with the 260 closes up to
then (only Clayton reads more than the last 3), and are scored on the last close, which has already happened and stays hidden until the calls are locked.
Benchmark is SPY. Real cases have no research yet (Cameron and Dillon are not wired to real sources), so the
mock bull and bear usually pass at the gate and Clayton's stats carry the call. Feed `iex` is the default;
`--feed sip` uses all US exchanges. The GitHub workflow **Real prices (Alpaca)** runs all this for free.

`--scan sp500|nasdaq100|both --top 10` looks at every stock in the index (S&P 500 list in `data/sp500.txt`,
refresh with `python3 -m predictors.market_data --refresh-sp500`) and keeps the most promising by
`scan_score`: a confident Clayton counts most, then the amount and one-sidedness of single-stock news.
`--news` has Dillon (`dillon_news.py`, Drew's agent) attach real Benzinga headlines from Alpaca's free news
feed, only those published before the decision close, skipping market wraps that name more than 3 tickers.

## Reading headlines (predictors/headlines.py, 2026-12-21)

Taylor picks a trade's direction from the research. Until now that used the practice word list, which matched letters
anywhere ("cut" in "Executive") and never asked who the news was about ("Goldman Sachs Downgrades Target" counted against
Goldman). `read(headline, ticker)` first checks that the headline is about the company, then looks for whole phrases.
Neutral is the default. It is free and uses no model.

- Dillon leaves out headlines where the company only rates somebody else; the all-day watch no longer wakes on them.
- Of Cameron's posts, only sourced facts can point a direction. Guesses still reach the debate.
- Settled rounds keep both readings (`learning.reading`), and the call book scores both (`Dillon:reading` next to
  `Dillon:headlines`), so new days show whether this helps.
- On 70,000 headline tags (Apr 29 to Dec 7, 2026) neither reading predicted the next day well enough to trade on. This
  fixes a misreading; it is not a proven edge.

`team.stock_history` now also reads settled rounds. They have no "case", so every stock used to look like "first time".

### Bear-market shorts (paper only)

With `TAYLOR_SHORTS=true`, on days labelled `bear` (`regimes.py`, not `crash`), the scan also marks up to two stocks that
closed at a new 52-week low on heavy volume (`setups.detect_short`). They go to the council like any other pick. The
practice rule takes the short whatever the vote says, unless Claude's final call is no. Limits: whole shares, $150 a
short, 2 a day, 5% stop, sold at the open and bought back before the close. The stop is good-till-canceled, so it stays
at the broker if the job stops running. The rule is about break-even in 10 years of tests, not a proven edge:
see `research/bear_shorts_2026-12-21.md` (`examples/bear_short_study.py`).
