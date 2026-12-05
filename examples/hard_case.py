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
Matthew (bear) runs as the free mock stand-in; Drew's agents are not changed.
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
from predictors.providers import _sentiment, get_provider  # noqa: E402
from predictors.round import public_view  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402
from research import cameron_x  # noqa: E402


def cameron_research(report):
    """Cameron's X report as research items for the council (same shape as Dillon's): a summary item,
    then one item per post, each dated by the post (so the leak audit checks every one)."""
    items = [{"agent": "Cameron", "ticker": report["ticker"], "source": report["source"],
              "timestamp": report["timestamp"], "finding": report["finding"][:400],
              "uncertainty": report["uncertainty"][:450], "links": report.get("source_links", [])[:8]}]
    for kind, key in (("Fact", "facts"), ("Speculation", "speculation")):
        for i in report.get(key, [])[:4]:
            label = "Unconfirmed claim (small or unverified account)" if i.get("unconfirmed") else kind
            tier = {"trusted": "trusted outlet/official", "established": "large verified account, not on trusted list",
                    "unvetted": "small or unverified account"}.get(i.get("source_tier"))
            items.append({"agent": "Cameron", "ticker": report["ticker"],
                          "source": f"X post by @{i['author']}" + (f" ({tier})" if tier else ""),
                          "timestamp": i["posted_at"], "finding": f"{label}: {i['claim']}"[:300], "links": [i["url"]]})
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


def run_case(ticker, decide_on, args, shared):
    """One hard case end to end. Returns its summary dict, or a dict with 'error'."""
    # 1. Prices and Dillon's headlines, cut at the decision close.
    try:
        case = alpaca_cases([ticker], news=True, feed=args.feed, decide_on=decide_on)[0]
    except MarketDataError as e:
        return {"ticker": ticker, "decide_on": decide_on, "error": f"Alpaca: {e}"}
    print(f"\n===== {ticker}: decide at the {case['as_of']} close (${case['prior_closes_usd'][-1]:g}), "
          f"{len(case['price_history_usd'])} closes, {len(case['research'])} Dillon headline(s)")

    # 2. Cameron on X, bounded to before the decision day.
    cam = None
    if args.cameron != "off":
        try:
            cam = shared["cameron"].report(ticker, days=max(1, min(7, args.cameron_days)), until=decide_on)
        except (cameron_x.SpendCapError, cameron_x.GrokError, ValueError) as e:
            return {"ticker": ticker, "decide_on": decide_on, "error": f"Cameron failed: {e}"}
        if args.cameron == "mock":
            cam["timestamp"] = f"{decide_on}T00:00:00Z"
        print("Cameron's full report:\n" + json.dumps(cam, indent=2))
        Path("runs").mkdir(exist_ok=True)
        Path(f"runs/hard_case_cameron_{ticker}.json").write_text(json.dumps(cam, indent=2))
        case["research"] = cameron_research(cam) + case["research"]
        print(f"Cameron ({cam['provider']}): window {cam.get('window')}, {len(cam['facts'])} fact(s), "
              f"{len(cam['speculation'])} speculation, ${cam['cost_usd']:.4f}")

    # 3. Leak audit before any paid Claude call.
    problems, cutoff = leak_audit(case)
    print(f"Leak audit (decision close {cutoff}): " + ("clean" if not problems else "; ".join(problems)))
    for r in case["research"]:
        print(f"  {r['agent']:8} {r.get('timestamp', '')[:19]}  {r['finding'][:110]}")
    if problems:
        return {"ticker": ticker, "decide_on": decide_on, "error": "leak audit: " + "; ".join(problems)}

    # 4. The council round: Patrick bull, Matthew bear (mock stand-in), Clayton stats, Taylor rules.
    claude = shared["claude"]
    spent_before = claude.cap.run_spent if claude else 0.0
    calls_before = len(claude.calls) if claude else 0
    try:
        r = run_council_round(case, shared["provider"], shared["ledger"], shared["emit"], taylor=shared["taylor"])
    except (SpendCapError, ClaudeError) as e:
        return {"ticker": ticker, "decide_on": decide_on, "error": f"Round stopped: {e}",
                "cameron_cost_usd": cam["cost_usd"] if cam else 0.0}

    # 5. Summary.
    o, s = r["outcome"], r["stats"]
    cam_items = [x for x in case["research"] if x["agent"] == "Cameron"]
    summary = {
        "ticker": ticker, "decided_at_close": case["as_of"], "entry_usd": o["entry_usd"],
        "outcome_date": case["outcome"]["date"], "outcome_close_usd": o["close_usd"], "actual_return_pct": o["return_pct"],
        "benchmark_return_pct": case["outcome"].get("benchmark_return_pct"),
        "cameron": cam and {"provider": cam["provider"], "window": cam.get("window"), "finding": cam["finding"],
                            "facts": len(cam["facts"]), "speculation": len(cam["speculation"]),
                            "late_posts_seen": cam.get("late_posts_seen"), "items": len(cam_items),
                            "items_with_link": sum(1 for x in cam_items if x.get("links")),
                            "items_with_uncertainty": sum(1 for x in cam_items if x.get("uncertainty")),
                            "lean": sum(_sentiment(x["finding"]) for x in cam_items),
                            "cost_usd": cam["cost_usd"]},
        "dillon_headlines": sum(1 for x in case["research"] if x["agent"] == "Dillon"),
        "clayton": {k: s.get(k) for k in ("direction", "forecast_usd", "expected_return_pct", "probability",
                                          "action", "summary")},
        "proposal": r["proposal"], "gate": r.get("gate"), "votes": r.get("votes"), "passed": r.get("passed"),
        "patrick": r["arguments"].get(BULL), "matthew_standin": r["arguments"].get(BEAR),
        "trade": bool(r["trade"]), "scores": r["scores"], "reviews": r["reviews"],
        "claude_cost_usd": round((claude.cap.run_spent if claude else 0.0) - spent_before, 4),
        "claude_calls": (len(claude.calls) if claude else 0) - calls_before,
    }
    print(json.dumps(summary, indent=2))
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--case", action="append", default=[], metavar="TICKER:YYYY-MM-DD",
                    help="a hard case (repeatable); the agents decide at that day's close")
    ap.add_argument("--ticker")
    ap.add_argument("--decide-on", metavar="YYYY-MM-DD")
    ap.add_argument("--cameron", choices=["mock", "grok", "off"], default="mock")
    ap.add_argument("--cameron-days", type=int, default=3, help="days of X posts before the decision day (1-7)")
    ap.add_argument("--patrick", choices=["mock", "claude"], default="mock")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--grok-limit", type=float, default=0.10, help="USD cap on Grok for this run (all cases)")
    ap.add_argument("--claude-limit", type=float, default=0.22, help="USD cap on Claude for this run (all cases)")
    ap.add_argument("--max-tokens", type=int, default=5000, help="Patrick's output cap per call (keeps the cap's reserve low)")
    ap.add_argument("--feed", default="iex")
    ap.add_argument("--ledger", default="runs/hard_case_ledger.jsonl")
    ap.add_argument("--out", default="runs/hard_case_report.json")
    ap.add_argument("--pace", type=float, default=1.5)
    args = ap.parse_args(argv)
    specs = [c.split(":", 1) for c in args.case]
    if args.ticker and args.decide_on:
        specs.append([args.ticker, args.decide_on])
    if not specs or any(len(x) != 2 for x in specs):
        ap.error("give --case TICKER:YYYY-MM-DD (repeatable), or --ticker and --decide-on")

    sender = TowersSender(pace=args.pace)
    emit = sender if sender.urls else (lambda event: None)
    kwargs = {}
    if args.cameron == "grok":
        kwargs = {"allow_spend": args.allow_spend,
                  "cap": cameron_x.SpendCap(run_limit=args.grok_limit, reserve=min(0.08, args.grok_limit))}
    provider, claude = get_provider("mock"), None
    if args.patrick == "claude":
        claude = ClaudeProvider(effort=args.effort, allow_spend=args.allow_spend, emit=emit, max_tokens=args.max_tokens,
                                cap=SpendCap(run_limit=args.claude_limit, total_limit=10.0))
        provider = RoutedProvider({BULL: claude}, default=provider)
    shared = {"cameron": cameron_x.get_x_provider(args.cameron, **kwargs) if args.cameron != "off" else None,
              "claude": claude, "provider": provider, "emit": emit, "ledger": Ledger(args.ledger),
              "taylor": Taylor()}  # one Taylor, so cash and the daily trade count carry across cases

    results = [run_case(t.upper(), d, args, shared) for t, d in specs]
    grok = sum((r.get("cameron") or {}).get("cost_usd", 0) + r.get("cameron_cost_usd", 0) for r in results)
    claude_spent = claude.cap.run_spent if claude else 0.0
    report = {"cases": results, "spend": {"grok_usd": round(grok, 4), "claude_usd": round(claude_spent, 4),
                                          "claude_calls": len(claude.calls) if claude else 0,
                                          "total_usd": round(grok + claude_spent, 4)},
              "towers": {"sent": sender.sent, "accepted": sender.accepted, "errors": sorted(set(sender.errors))}
              if sender.urls else None}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2))
    for r in results:
        if r.get("error"):
            print(f"{r['ticker']}: {r['error']}")
    print(f"\nSpend: Grok ${grok:.4f} + Claude ${claude_spent:.4f} = ${grok + claude_spent:.4f}")
    if sender.urls:
        print(f"Towers: {sender.accepted} of {sender.sent} events accepted")
    return 1 if any(r.get("error") for r in results) or (sender.urls and sender.errors) else 0


if __name__ == "__main__":
    sys.exit(main())
