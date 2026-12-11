"""Paper-only ballot guidance and source-checked review of confirmed broker exits."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from .council import BEAR, BULL, council_agents


def ballot_guidance(ledger, agent):
    votes = [r["data"]["vote"] for r in ledger.records("vote", agent=agent)
             if r["data"].get("vote") in {"yes", "no"}][-100:]
    return (f"Paper learning aims to back roughly half of opportunities over time. Your recent "
            f"record is {votes.count('yes')} yes out of {len(votes)} recorded ballots. "
            "Give plausible borderline ideas a fair chance to generate practice evidence. "
            "Keep your probability estimate honest and reject unsupported or unsafe setups. "
            "This is a learning target over many calls, not a quota for this ballot.")


def broker_reviews(state, cameron, provider, matthew, emit, log):
    """Review a broker exit once it exists, even if the original round settled days earlier."""
    if matthew is None:
        return
    bull, bear, _ = council_agents(provider)
    for path in sorted((state.root / "paper").glob("*.json")):
        fill = json.loads(path.read_text(encoding="utf-8"))
        if fill.get("status") != "closed":
            continue
        settled = next((state.root / "settled").glob(f"*/{path.name}"), None)
        if settled is None:
            continue
        rec = json.loads(settled.read_text(encoding="utf-8"))
        modes = rec.get("learning", {}).get("modes", {})
        if modes.get(BULL) != "claude" or modes.get(BEAR) != "openai":
            continue
        reviews = rec.setdefault("post_trade_reviews", {})
        if BULL in reviews and BEAR in reviews:
            continue
        summary = {key: fill[key] for key in ("status", "qty", "entry_price", "exit_price", "pnl_usd")}
        summary.update(hold_days=fill.get("hold_days", 1), exit_at=fill.get("exit_at"))
        summary["side"] = (rec.get("proposal") or {}).get("side")
        summary["market_session_review"] = rec["outcome"].get("date")
        symbol, run_id = rec["ticker"], rec["run_id"]

        def save():
            temp = settled.with_suffix(".tmp")
            temp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
            temp.replace(settled)

        if "cameron_post_trade" not in rec:
            state.ledger.append("broker_result_for_cameron", run_id, summary, agent="Taylor")
            emit({"type": "note", "agent": "Taylor", "kind": "paper-review", "symbol": symbol,
                  "text": f"Confirmed paper exit, P&L ${summary['pnl_usd']:+.2f}. Cameron, check possible drivers."})
            evidence = cameron(symbol, summary)
            rec["cameron_post_trade"] = evidence
            save()
            state.ledger.append("post_trade_evidence", run_id, evidence, agent="Cameron")
            emit({"type": "note", "agent": "Cameron", "kind": "paper-review", "symbol": symbol,
                  "text": f"Sent Patrick and Matthew {len(evidence['items'])} linked observations to assess."})
        for agent in (bull, bear):
            name = agent.name
            if name in reviews or name not in rec["arguments"]:
                continue
            vote = rec.get("votes", {}).get(name) or {"vote": "pass", "reason": "No recorded ballot"}
            profitable = summary["pnl_usd"] > 0
            outcome = {"alpaca_paper": summary, "cameron_post_trade": rec["cameron_post_trade"],
                       "vote_correct": (vote["vote"] == "yes") == profitable if vote["vote"] in {"yes", "no"} else None,
                       "ticker": symbol}
            review = agent.review_call(rec["arguments"][name], vote, outcome)
            reviews[name] = {"review": review, "vote_correct": outcome["vote_correct"],
                             "reviewed_on": datetime.now(ZoneInfo("America/New_York")).date().isoformat()}
            save()
            state.ledger.append("broker_review", run_id, reviews[name], agent=name)
            emit({"type": "note", "agent": name, "kind": "paper-review", "symbol": symbol,
                  "text": f"Broker outcome lesson to test: {review['improvement_hypothesis']}"})
        log(f"Reviewed Taylor's confirmed {symbol} paper exit with Cameron's evidence.")
        break  # One closed position's evidence and review per daily invocation.
