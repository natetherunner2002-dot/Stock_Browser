"""Council practice rounds: Taylor proposes, Patrick (bull) argues for, Matthew (bear)
argues against, Clayton checks the stats, all three vote yes/no, 2 of 3 passes,
then Taylor's risk checks decide. Fictional cases, simulated trades.

    python3 examples/council_round.py                         # free: mock bull/bear, stats Clayton
    python3 examples/council_round.py --provider ollama       # bull/bear on a local Ollama model (free)
    ANTHROPIC_API_KEY=... python3 examples/council_round.py --claude Patrick --allow-spend --case ACME
                                                              # Patrick on Claude (paid, capped)
    TOWERS_URL=https://agent-towers.onrender.com/events TOWERS_KEY=<WRITE_KEY> \\
        python3 examples/council_round.py --pace 1.5          # also light up the live towers

Everything is appended to the hash-chained ledger (default runs/ledger.jsonl).
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.cases import practice_cases, price_history  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, RoutedProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BEAR, BULL, STATS, Taylor, run_council_round  # noqa: E402
from predictors.ledger import Ledger  # noqa: E402
from predictors.market_data import MarketDataError, add_source_args, alpaca_cases, tickers_arg  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402


def thin_case():
    """A fictional idea with one unconfirmed rumor: the gate should stop it before any vote."""
    closes = [22.0, 22.3, 22.1]
    return {"case_id": "THIN", "ticker": "THIN", "horizon": "next session close", "benchmark": "S&P 500",
            "benchmark_expected_return_pct": 0.05, "prior_closes_usd": closes,
            "price_history_usd": price_history(closes, seed="THIN"),
            "research": [{"agent": "Cameron", "ticker": "THIN", "source": "Mock Twitter (X)",
                          "timestamp": "2026-12-04T16:00:00Z",
                          "finding": "One anonymous account claims THIN has a record deal coming.",
                          "uncertainty": "Single unverified post; no news coverage."}],
            "outcome": {"close_usd": 21.6, "benchmark_return_pct": 0.1}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default="mock", help="model for Patrick and Matthew: mock (default) or ollama")
    ap.add_argument("--claude", action="append", default=[], choices=[BULL, BEAR], metavar="AGENT",
                    help="put Patrick and/or Matthew on Claude (paid); repeatable")
    ap.add_argument("--allow-spend", action="store_true", help="required for --claude")
    ap.add_argument("--model", help="Claude model (default claude-opus-5-5)")
    ap.add_argument("--effort", help="Claude effort: low, medium, high (default), xhigh or max")
    ap.add_argument("--run-limit", type=float, default=1.00, help="USD cap on Claude for this run")
    ap.add_argument("--total-limit", type=float, default=10.00, help="USD cap on Claude across logged runs")
    ap.add_argument("--debate-turns", type=int, default=3, choices=range(0, 4), metavar="0-3",
                    help="debate before the vote: Matthew rebuts, Patrick answers, Matthew's final word (0 = off)")
    ap.add_argument("--case", action="append", help="case id or ticker to run (default: all)")
    add_source_args(ap)
    ap.add_argument("--ledger", default="runs/ledger.jsonl")
    ap.add_argument("--pace", type=float, default=0.0, help="seconds between events sent to the towers")
    ap.add_argument("--json", action="store_true", help="print full results as JSON")
    args = ap.parse_args(argv)

    if args.source == "alpaca":
        try:
            pool = alpaca_cases(tickers_arg(args.tickers), feed=args.feed, news=args.news, scan=args.scan,
                                top=args.top, log=lambda m: print(m, file=sys.stderr))
        except MarketDataError as e:
            print(f"Alpaca: {e}")
            return 1
        for c in pool:
            print(f"{c['ticker']}: real closes from Alpaca, decided at the {c['as_of']} close, "
                  f"scored on the {c['outcome']['date']} close, {len(c['research'])} headline(s)", file=sys.stderr)
    else:
        pool = practice_cases() + [thin_case()]
    cases = [c for c in pool if not args.case or c["case_id"] in args.case or c["ticker"] in args.case]
    ledger = Ledger(args.ledger)
    sender = TowersSender(pace=args.pace)
    emit = sender if sender.urls else (lambda event: None)
    provider = claude = get_provider(args.provider)
    if args.claude:
        claude = ClaudeProvider(model=args.model, effort=args.effort, allow_spend=args.allow_spend, emit=emit,
                                cap=SpendCap(run_limit=args.run_limit, total_limit=args.total_limit))
        provider = RoutedProvider({n: claude for n in args.claude}, default=provider)
    taylor = Taylor()  # one Taylor for the session, so the daily trade limit and cash carry across cases

    results, stopped = [], None
    for case in cases:
        try:
            results.append(run_council_round(case, provider, ledger, emit, taylor=taylor,
                                             debate_turns=args.debate_turns))
        except (SpendCapError, ClaudeError) as e:
            stopped = f"{case['case_id']}: stopped, {e}"
            break
    ledger.verify()

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print(f"\n{r['ticker']}  (run {r['run_id']})")
            s = r["stats"]
            print(f"  Clayton stats: {s['direction']} {s['expected_return_pct']:+.2f}% p={s['probability']:.2f} "
                  f"({s['action']})")
            p = r["proposal"]
            if not p:
                print("  Taylor: no proposal (neutral research, flat stats)")
                continue
            print(f"  Taylor proposes {p['side']} {p['qty']} @ ${p['entry_usd']:g} ({p['why']})")
            for n in (BULL, BEAR, STATS):
                g = r["gate"][n]
                print(f"  {n:8} worth a vote? {'yes' if g['worth_voting'] else 'no '} {g['reason']}")
            if not r["votes"]:
                print("  No vote: not enough of them were confident. No trade.")
                continue
            for t in r.get("debate") or []:
                print(f"  debate {t['turn']}: {t['speaker']} -> {t['to']} ({t['kind']}, now {t['probability']:.0%}"
                      f"{', changed mind' if t['changed_mind'] else ''}): {t['reply']}")
            for n in (BULL, BEAR):
                a = r["arguments"][n]
                print(f"  {n:8} {a['stance']:7} p(profit)={a['probability']:.2f}  vote {r['votes'][n]['vote']}")
            print(f"  {STATS:8} {'stats':7} vote {r['votes'][STATS]['vote']}: {r['votes'][STATS]['reason']}")
            failed = [c for c, ok in r["risk_checks"] if not ok]
            if r["trade"]:
                print(f"  Trade placed. Closed ${r['outcome']['close_usd']:g}, P&L ${r['outcome']['taylor_pnl_usd']:+.2f}")
            elif not r["passed"]:
                print(f"  Vote failed. The trade would have made ${r['outcome']['proposed_trade_pnl_usd']:+.2f}")
            else:
                print(f"  Risk check blocked it: {'; '.join(failed)}")
            for n, sc in r["scores"].items():
                if "vote_correct" in sc:
                    print(f"    {n} vote {'right' if sc['vote_correct'] else 'wrong'}, review: {r['reviews'][n]['category']}")
    if args.claude:
        print(f"\nClaude spend this run: ${claude.cap.run_spent:.4f} over {len(claude.calls)} call(s); "
              f"all logged runs: ${claude.cap.total_spent():.4f}")
    if stopped:
        print(stopped)
    print(f"\nLedger: {args.ledger} ({len(ledger.records())} records, hash chain verified)")
    if sender.urls:
        print(f"Towers: {sender.accepted} of {sender.sent} events accepted")
        for e in sorted(set(sender.errors)):
            print(f"  {e}")
        return 1 if sender.errors or stopped else 0
    print("Towers: not sent (set TOWERS_URL to send)")
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
