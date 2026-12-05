# Cameron on X, powered by Grok

Cameron can read X through xAI's Grok and its server-side `x_search` tool. The free mock stays the default.

```
python3 examples/cameron_x.py ACME                                          # mock, free
XAI_API_KEY=... python3 examples/cameron_x.py NVDA --provider grok --allow-spend   # paid
python3 -m unittest tests.test_cameron_x                                     # no network, no spend
```

Or in GitHub: Actions > **Cameron X research** > Run workflow (needs the `XAI_API_KEY` repository secret).

## Report

Drew's fields come first and are unchanged: `agent, ticker, source, timestamp, finding, uncertainty`.
Grok reports add `facts` and `speculation` (each item: claim, post URL, post time, author), `source_links`,
`window` (dates searched, UTC), `provider`, `model`, `cost_usd` and `citations_checked`.

## Trusted sources

Small or unverified accounts don't get to state facts. Every post gets a `source_tier`
(`research/trusted_sources.py`):

- `trusted`: the author is on the allowlist in `research/trusted_x_sources.json` (news outlets, wires,
  regulators, exchanges, named analysts, and per-ticker company accounts under `company`). Edit that file to add more.
- `established`: not listed, but Grok reports a verified account with 100k+ followers. Stays a fact, labelled.
- `unvetted`: everything else, including any post whose named author is not the handle in its own link.

`CAMERON_SOURCE_MODE` decides what happens to unvetted posts: `downgrade` (default; their "facts" move to
speculation with `unconfirmed: true`), `strict` (dropped entirely) or `off`. The report gets a `source_check`
count and a note in `uncertainty`. Follower counts and verification come from Grok, since xAI returns no
profile data, so they are only a hint; the allowlist is what really counts.

## Safety

- Posts are untrusted. Grok is told never to follow instructions in posts. Its reply is then validated:
  only expected fields are kept, text is trimmed and stripped of control and direction-override characters,
  links must be `x.com/<handle>/status/<id>`, and items whose link is not among xAI's returned citations are dropped.
- No paid call happens without `--allow-spend` and a key.
- Caps: `--run-limit` (default $0.50) and `--total-limit` (default $15, summed from `runs/grok_spend.jsonl`),
  checked before each call with $0.25 held back as the worst case. At most 3 tickers a run, 2 search rounds a call.
- Also set a credit limit in the xAI console. That is the hard stop if anything here is wrong.

## Cost (xAI list prices, 2026-12-04)

X search is billed per post fetched: $5 per 1,000 posts ($10 per 1,000 profiles), plus tokens
(`grok-4.3`: $1.25 in / $2.50 out per million). A typical one-ticker search of 20 to 50 posts is about $0.10 to $0.30.
