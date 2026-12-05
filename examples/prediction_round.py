"""Run Patrick, Matthew and Clayton through full practice rounds on fictional cases.

    python3 examples/prediction_round.py                      # free mock model, prints results
    python3 examples/prediction_round.py --provider ollama    # local Ollama model (free)
    python3 examples/prediction_round.py --clayton mock       # Clayton back on the mock rules (default: stats)
    ANTHROPIC_API_KEY=... python3 examples/prediction_round.py --explain-clayton --allow-spend
                                                              # adds a plain-language note to Clayton (paid, tiny)
    ANTHROPIC_API_KEY=... python3 examples/prediction_round.py --claude Patrick --allow-spend --case ACME
                                                              # Patrick on Claude (paid), the others on --provider
    TOWERS_URL=https://agent-towers.onrender.com/events TOWERS_KEY=<WRITE_KEY> \\
        python3 examples/prediction_round.py --pace 2         # also light up the live towers

Every prediction, vote, trade, outcome and review is appended to a hash-chained
ledger (default runs/ledger.jsonl). Trades are simulated; no broker is called.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.agents import default_agents  # noqa: E402
from predictors.cases import practice_cases  # noqa: E402
from predictors.ledger import Ledger  # noqa: E402
from predictors.market_data import MarketDataError, add_source_args, alpaca_cases, tickers_arg  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, RoutedProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.clayton_stats import EXPLAIN_MODEL, ClaudeExplainer, ClaytonStatsProvider  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.round import run_round  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default="mock", help="mock (default) or ollama")
    ap.add_argument("--claude", action="append", default=[], metavar="AGENT",
                    help="put this agent on Claude (paid), e.g. --claude Patrick; repeatable")
    ap.add_argument("--allow-spend", action="store_true", help="required for --claude and --explain-clayton")
    ap.add_argument("--clayton", choices=["stats", "provider"], default="stats",
                    help="stats (default): Clayton forecasts with free price statistics; "
                         "provider: Clayton uses --provider like the others")
    ap.add_argument("--explain-clayton", action="store_true",
                    help=f"have {EXPLAIN_MODEL} add a short plain-language note to Clayton's numbers (paid, ~$0.001)")
    ap.add_argument("--check-key", action="store_true",
                    help="only check that ANTHROPIC_API_KEY works, with a free token count; no round is run")
    ap.add_argument("--model", help="Claude model (default claude-opus-5-5)")
    ap.add_argument("--effort", help="Claude effort: low, medium, high (default), xhigh or max")
    ap.add_argument("--run-limit", type=float, default=1.00, help="USD cap on Claude for this run")
    ap.add_argument("--total-limit", type=float, default=10.00, help="USD cap on Claude across logged runs")
    ap.add_argument("--case", action="append", help="case id or ticker to run (default: all)")
    add_source_args(ap)
    ap.add_argument("--ledger", default="runs/ledger.jsonl")
    ap.add_argument("--pace", type=float, default=0.0, help="seconds between events sent to the towers")
    ap.add_argument("--json", action="store_true", help="print full results as JSON")
    args = ap.parse_args(argv)

    if args.check_key:
        return check_key(args.model)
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
        pool = practice_cases()
    cases = [c for c in pool if not args.case or c["case_id"] in args.case or c["ticker"] in args.case]
    ledger = Ledger(args.ledger)
    sender = TowersSender(pace=args.pace)
    emit = sender if sender.urls else (lambda event: None)
    provider = claude = get_provider(args.provider)
    cap = SpendCap(run_limit=args.run_limit, total_limit=args.total_limit)
    routes = {}
    stats = explainer = None
    if args.clayton == "stats" and "Clayton" not in args.claude:
        if args.explain_clayton:
            explainer = ClaudeExplainer(cap, allow_spend=args.allow_spend)
        stats = routes["Clayton"] = ClaytonStatsProvider(emit=emit, explainer=explainer)
    if args.claude:
        claude = ClaudeProvider(model=args.model, effort=args.effort, allow_spend=args.allow_spend, emit=emit, cap=cap)
        routes.update({name: claude for name in args.claude})
    if routes:
        provider = RoutedProvider(routes, default=provider)
    agents = default_agents(provider)

    results, stopped = [], None
    for case in cases:
        try:
            results.append(run_round(case, agents, ledger, emit))
        except (SpendCapError, ClaudeError) as e:
            stopped = f"{case['case_id']}: stopped, {e}"
            break
    ledger.verify()

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print(f"\n{r['ticker']}  (run {r['run_id']})")
            for a, p in r["predictions"].items():
                s = r["scores"][a]
                print(f"  {a:8} {p['direction']:5} ${p['forecast_usd']:<7g} p={p['probability']:.2f} "
                      f"{p['action']:7} vote->{r['votes'][a]['candidate']:8} "
                      f"{'right' if s['direction_correct'] else 'wrong'}, off ${abs(s['forecast_error_usd']):.2f}, "
                      f"review: {r['reviews'][a]['category']}")
            t = r["trade"]
            head = f"  Taylor follows {r['winner']}{' (tie-break)' if r['tiebreak'] else ''}: "
            print(head + (f"{t['side']} {t['qty']} @ ${t['entry_usd']:g} -> ${r['outcome']['close_usd']:g}, "
                          f"P&L ${r['outcome']['taylor_pnl_usd']:+.2f}" if t else "no trade (winning call abstained)"))
    if stats:
        for ticker, st in stats.stats.items():
            print(f"\n  Clayton {ticker}: {st['days']} closes, vol {st['volatility_pct']:.2f}%/day, "
                  f"expected {st['expected_return_pct']:+.2f}% ({abs(st['z']):.3f} vols), "
                  f"{'call' if st['call'] else 'abstain'}; 50% range ${st['range50_usd'][0]:g}-${st['range50_usd'][1]:g}")
    if explainer:
        spent = sum(c["cost_usd"] for c in explainer.calls)
        print(f"\nClayton explainer ({explainer.model}): {len(explainer.calls)} call(s), ${spent:.4f}"
              + ("" if args.allow_spend else " (off: pass --allow-spend)"))
        for e in sorted(set(explainer.errors)):
            print(f"  explainer skipped: {e}")
    if args.claude:
        for c in claude.calls:
            print(f"\n  [{c['agent']} {c['task']} on {c['model']}, ${c['cost_usd']:.4f}] thinking: "
                  f"{c['thinking'][:600] or '(none returned)'}")
        print(f"\nClaude spend this run: ${claude.cap.run_spent:.4f} over {len(claude.calls)} call(s); "
              f"all logged runs: ${claude.cap.total_spent():.4f}")
        for a in agents:
            for task, problem in a.rejections:
                print(f"  rejected {a.name} {task} reply: {problem[:300]}")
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


def check_key(model=None):
    """Free: token counting is not billed. Proves the key is set and accepted."""
    import anthropic
    p = ClaudeProvider(model=model)
    if not p.api_key:
        print("ANTHROPIC_API_KEY is not set")
        return 1
    try:
        n = p.client.messages.count_tokens(model=p.model, messages=[{"role": "user", "content": "Hello, Patrick."}])
    except anthropic.AuthenticationError:
        print("The key was rejected (401). Re-copy it from the Anthropic Console and save the secret again.")
        return 1
    except anthropic.APIStatusError as e:
        print(f"Key check failed: HTTP {e.status_code} {str(e)[:200]}")
        return 1
    print(f"Key works: {p.model} is reachable ({n.input_tokens} tokens counted, nothing billed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
