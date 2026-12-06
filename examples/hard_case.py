"""A hard real-stock replay for Nate's agents (Cameron on X, Patrick on Claude, Clayton on stats).

    python3 examples/hard_case.py --ticker RBRK --decide-on 2026-11-30 \\
        --cameron grok --patrick claude --allow-spend          # paid (capped)
    python3 examples/hard_case.py --ticker RBRK --decide-on 2026-11-30   # free: mock Cameron and Patrick

The agents decide at the --decide-on close and are scored on the next session's close.
Nothing from after the decision close may reach them:
  - prices: the case holds closes up to the decision day only (the next close is the hidden outcome);
  - Dillon's headlines: only articles published before the decision close (Alpaca news);
  - Cameron: Grok's x_search is bounded to posts before 00:00 UTC on the decision day (xAI's to_date is
    exclusive), and any post Grok dates on or after that day is dropped;
  - a leak audit checks the public case (everything an agent sees) before any paid Claude call, and stops
    the run if the outcome's date or price, or any research dated after the decision close, is in it.
Pass --matthew openai --allow-spend to test Matthew using the same case.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.claude_provider import ClaudeError, ClaudeProvider, RoutedProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BULL, BEAR, STATS, Taylor, run_council_round  # noqa: E402
from predictors.ledger import Ledger  # noqa: E402
from predictors.market_data import MarketDataError, alpaca_cases, close_time_utc  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.openai_provider import OpenAIError, OpenAIProvider  # noqa: E402
from predictors.round import public_view  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402
from research import cameron_x  # noqa: E402


class EvaluationTaylor(Taylor):
    """Supply a hypothetical buy for debate while leaving execution disabled."""

    def propose(self, case, stats):
        proposal = super().propose(case, stats)
        if proposal is None:
            proposal = super().propose(case, {**stats, "direction": "up"})
            proposal["why"] = "hypothetical buy for historical evaluation; no trade will be placed"
        return proposal

    def risk_checks(self, proposal):
        return [*super().risk_checks(proposal), ("evaluation only", False)]


def cameron_research(report):
    """Cameron's X report as research items for the council (same shape as Dillon's): a summary item,
    then one item per post, each dated by the post (so the leak audit checks every one)."""
    items = [{"agent": "Cameron", "ticker": report["ticker"], "source": report["source"],
              "timestamp": report["timestamp"], "finding": report["finding"][:400],
              "uncertainty": report["uncertainty"][:450], "links": report.get("source_links", [])[:8]}]
    for kind, key in (("Fact", "facts"), ("Speculation", "speculation")):
        for i in report.get(key, [])[:4]:
            items.append({"agent": "Cameron", "ticker": report["ticker"], "source": f"X post by @{i['author']}",
                          "timestamp": i["posted_at"], "finding": f"{kind}: {i['claim']}"[:300], "links": [i["url"]]})
    return items


def leak_audit(case):
    """Problems that would let an agent see the answer. Empty list = clean."""
    problems = []
    pub = public_view(case)
    text = json.dumps(pub)
    out = case["outcome"]
    cutoff = close_time_utc(case["as_of"]).strftime("%Y-%m-%dT%H:%M:%SZ")
    if out["date"] in text:
        problems.append(f"the outcome date {out['date']} appears in what the agents see")
    if not out["date"] > pub["as_of"]:
        problems.append(f"the outcome day {out['date']} is not after the decision day {pub['as_of']}")
    if pub["price_history_usd"][-1] != pub["prior_closes_usd"][-1]:
        problems.append("price history and prior closes end on different days")
    for r in pub["research"]:
        ts = (r.get("timestamp") or "").replace("+00:00", "Z")
        if not ts or ts[:19] > cutoff[:19]:
            problems.append(f"{r['agent']} research dated {ts or 'unknown'} is after the decision close {cutoff}")
    return problems, cutoff


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--decide-on", required=True, metavar="YYYY-MM-DD")
    ap.add_argument("--cameron", choices=["mock", "grok", "off"], default="mock")
    ap.add_argument("--cameron-days", type=int, default=3, help="days of X posts before the decision day (1-7)")
    ap.add_argument("--patrick", choices=["mock", "claude"], default="mock")
    ap.add_argument("--matthew", choices=["mock", "openai"], default="mock")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--debate-only", action="store_true", help="Always test a proposal and block simulated execution")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--grok-limit", type=float, default=0.10, help="USD cap on Grok for this run")
    ap.add_argument("--claude-limit", type=float, default=0.22, help="USD cap on Claude for this run")
    ap.add_argument("--max-tokens", type=int, default=5000, help="Patrick's output cap per call (keeps the cap's reserve low)")
    ap.add_argument("--feed", default="iex")
    ap.add_argument("--ledger", default="runs/hard_case_ledger.jsonl")
    ap.add_argument("--out", default="runs/hard_case_report.json")
    ap.add_argument("--pace", type=float, default=1.5)
    args = ap.parse_args(argv)
    if args.matthew == "openai" and not args.allow_spend:
        ap.error("--matthew openai requires --allow-spend")
    ticker = args.ticker.upper()
    try:
        matthew = OpenAIProvider(args.claude_limit, 10.0) if args.matthew == "openai" else None
        if matthew:
            matthew.check_access()
    except OpenAIError as e:
        ap.error(str(e))

    # 1. Prices and Dillon's headlines, cut at the decision close.
    try:
        case = alpaca_cases([ticker], news=True, feed=args.feed, decide_on=args.decide_on)[0]
    except MarketDataError as e:
        print(f"Alpaca: {e}")
        return 1
    print(f"{ticker}: decide at the {case['as_of']} close (${case['prior_closes_usd'][-1]:g}), "
          f"{len(case['price_history_usd'])} closes, {len(case['research'])} Dillon headline(s)")

    # 2. Cameron on X, bounded to before the decision day.
    cam = None
    if args.cameron != "off":
        kwargs = {}
        if args.cameron == "grok":
            kwargs = {"allow_spend": args.allow_spend,
                      "cap": cameron_x.SpendCap(run_limit=args.grok_limit, reserve=min(0.08, args.grok_limit))}
        try:
            cam = cameron_x.get_x_provider(args.cameron, **kwargs).report(
                ticker, days=max(1, min(7, args.cameron_days)), until=args.decide_on)
        except (cameron_x.SpendCapError, cameron_x.GrokError, ValueError) as e:
            print(f"Cameron failed: {e}")
            return 1
        if args.cameron == "mock":
            cam["timestamp"] = f"{args.decide_on}T00:00:00Z"
        print("Cameron's full report:\n" + json.dumps(cam, indent=2))
        Path("runs").mkdir(exist_ok=True)
        Path("runs/hard_case_cameron.json").write_text(json.dumps(cam, indent=2))
        case["research"] = cameron_research(cam) + case["research"]
        print(f"Cameron ({cam['provider']}): window {cam.get('window')}, {len(cam['facts'])} fact(s), "
              f"{len(cam['speculation'])} speculation, ${cam['cost_usd']:.4f}")

    # 3. Leak audit before any paid Claude call.
    problems, cutoff = leak_audit(case)
    print(f"Leak audit (decision close {cutoff}): " + ("clean" if not problems else "; ".join(problems)))
    for r in case["research"]:
        print(f"  {r['agent']:8} {r.get('timestamp', '')[:19]}  {r['finding'][:110]}")
    if problems:
        return 2

    # 4. The council round: Patrick bull, Matthew bear (mock stand-in), Clayton stats, Taylor rules.
    sender = TowersSender(pace=args.pace)
    emit = sender if sender.urls else (lambda event: None)
    default_provider = get_provider("mock")
    claude = None
    if args.patrick == "claude":
        claude = ClaudeProvider(effort=args.effort, allow_spend=args.allow_spend, emit=emit, max_tokens=args.max_tokens,
                                cap=SpendCap(run_limit=args.claude_limit, total_limit=10.0))
    routes = {name: backend for name, backend in ((BULL, claude), (BEAR, matthew)) if backend}
    provider = RoutedProvider(routes, default=default_provider)
    try:
        ledger = Ledger(args.ledger)
        r = run_council_round(case, provider, ledger, emit, taylor=EvaluationTaylor() if args.debate_only else Taylor(),
                              matthew_rebuttal=matthew is not None)
    except (SpendCapError, ClaudeError, OpenAIError) as e:
        print(f"Round stopped: {e}")
        return 1

    # 5. Report.
    o = r["outcome"]
    s = r["stats"]
    summary = {
        "ticker": ticker, "decided_at_close": case["as_of"], "entry_usd": o["entry_usd"],
        "outcome_date": case["outcome"]["date"], "outcome_close_usd": o["close_usd"], "actual_return_pct": o["return_pct"],
        "benchmark_return_pct": case["outcome"].get("benchmark_return_pct"),
        "cameron": cam and {"provider": cam["provider"], "window": cam.get("window"), "finding": cam["finding"],
                            "facts": len(cam["facts"]), "speculation": len(cam["speculation"]),
                            "cost_usd": cam["cost_usd"]},
        "clayton": {"direction": s["direction"], "expected_return_pct": s["expected_return_pct"],
                    "probability": s["probability"], "action": s.get("action"), "summary": s.get("summary")},
        "proposal": r["proposal"], "gate": r.get("gate"), "votes": r.get("votes"),
        "patrick": r["arguments"].get(BULL), "matthew_standin": r["arguments"].get(BEAR),
        "trade": bool(r["trade"]), "scores": r["scores"], "reviews": r["reviews"],
        "claude_cost_usd": round(claude.cap.run_spent, 4) if claude else 0.0,
        "claude_calls": len(claude.calls) if claude else 0,
        "towers": {"sent": sender.sent, "accepted": sender.accepted, "errors": sorted(set(sender.errors))}
        if sender.urls else None,
    }
    if matthew:
        summary["matthew"] = summary.pop("matthew_standin")
        rebuttals = ledger.records(kind="rebuttal", run_id=r["run_id"], agent=BEAR)
        summary["matthew_rebuttal"] = rebuttals[0]["data"] if rebuttals else None
        summary["matthew_reserved_usd"] = round(matthew.cap.run_spent, 6)
        summary["matthew_openai_calls"] = matthew.completed_calls
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(summary, indent=2))
    print("\n" + json.dumps(summary, indent=2))
    total = (cam["cost_usd"] if cam else 0) + summary["claude_cost_usd"]
    print(f"\nSpend: Grok ${cam['cost_usd'] if cam else 0:.4f} + Claude ${summary['claude_cost_usd']:.4f} = ${total:.4f}")
    if sender.urls:
        print(f"Towers: {sender.accepted} of {sender.sent} events accepted")
        return 1 if sender.errors else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
