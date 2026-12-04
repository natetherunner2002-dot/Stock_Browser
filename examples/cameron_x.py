"""Cameron's X research for one or more tickers.

    python3 examples/cameron_x.py ACME                          # free mock (default)
    XAI_API_KEY=... python3 examples/cameron_x.py NVDA --provider grok --allow-spend

Grok searches X (posts from the last --days days) with xAI's x_search tool and
returns Drew's report fields plus post links, post times, facts vs speculation.
Paid calls need both --allow-spend and XAI_API_KEY, and stop at the spend caps
(--run-limit per run, --total-limit across runs, logged in runs/grok_spend.jsonl).
Reports are appended to runs/cameron_reports.jsonl. Set TOWERS_URL and
TOWERS_KEY to also light Cameron's tower.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.towers import TowersSender  # noqa: E402
from research.cameron_x import GrokError, SpendCap, SpendCapError, get_x_provider, to_event  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--provider", default="mock", help="mock (default, free) or grok (paid)")
    ap.add_argument("--allow-spend", action="store_true", help="required for grok")
    ap.add_argument("--days", type=int, default=1, help="how many days of posts to search (1-7)")
    ap.add_argument("--model", help="xAI model (default XAI_MODEL or grok-4.3)")
    ap.add_argument("--run-limit", type=float, default=0.50, help="USD cap for this run")
    ap.add_argument("--total-limit", type=float, default=15.00, help="USD cap across all logged runs")
    ap.add_argument("--max-tickers", type=int, default=3)
    ap.add_argument("--out", default="runs/cameron_reports.jsonl")
    args = ap.parse_args(argv)

    if len(args.tickers) > args.max_tickers:
        ap.error(f"{len(args.tickers)} tickers is more than --max-tickers {args.max_tickers}")
    days = max(1, min(7, args.days))
    kwargs = {}
    if args.provider == "grok":
        kwargs = {"model": args.model, "allow_spend": args.allow_spend,
                  "cap": SpendCap(run_limit=args.run_limit, total_limit=args.total_limit)}
    provider = get_x_provider(args.provider, **kwargs)
    sender = TowersSender()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    failed = 0
    for ticker in args.tickers:
        try:
            report = provider.report(ticker, days=days)
        except SpendCapError as e:
            print(f"{ticker}: stopped, {e}")
            failed += 1
            break
        except (GrokError, ValueError) as e:
            print(f"{ticker}: failed, {e}")
            failed += 1
            continue
        with out.open("a") as f:
            f.write(json.dumps(report) + "\n")
        print(json.dumps(report, indent=2))
        if sender.urls:
            sender(to_event(report))

    if args.provider == "grok":
        print(f"\nSpent this run: ${provider.cap.run_spent:.4f} (all runs: ${provider.cap.total_spent():.4f})")
    if sender.urls:
        print(f"Towers: {sender.accepted} of {sender.sent} reports accepted")
        failed += len(set(sender.errors))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
