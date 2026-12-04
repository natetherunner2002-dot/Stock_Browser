"""Run Patrick, Matthew and Clayton through full practice rounds on fictional cases.

    python3 examples/prediction_round.py                      # free mock model, prints results
    python3 examples/prediction_round.py --provider ollama    # local Ollama model (free)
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
from predictors.providers import get_provider  # noqa: E402
from predictors.round import run_round  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default="mock", help="mock (default) or ollama")
    ap.add_argument("--case", action="append", help="case id to run (default: all)")
    ap.add_argument("--ledger", default="runs/ledger.jsonl")
    ap.add_argument("--pace", type=float, default=0.0, help="seconds between events sent to the towers")
    ap.add_argument("--json", action="store_true", help="print full results as JSON")
    args = ap.parse_args(argv)

    cases = [c for c in practice_cases() if not args.case or c["case_id"] in args.case]
    agents = default_agents(get_provider(args.provider))
    ledger = Ledger(args.ledger)
    sender = TowersSender(pace=args.pace)
    emit = sender if sender.urls else (lambda event: None)

    results = [run_round(case, agents, ledger, emit) for case in cases]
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
    print(f"\nLedger: {args.ledger} ({len(ledger.records())} records, hash chain verified)")
    if sender.urls:
        print(f"Towers: {sender.accepted} of {sender.sent} events accepted")
        for e in sorted(set(sender.errors)):
            print(f"  {e}")
        return 1 if sender.errors else 0
    print("Towers: not sent (set TOWERS_URL to send)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
