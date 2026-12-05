"""One full practice round: research -> independent predictions -> lock -> votes ->
Taylor's simulated paper trade -> outcome -> self-reviews.

The outcome is read from the case only after every prediction, vote and the
trade are recorded in the ledger. Nothing here talks to a broker.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

from .ledger import utc_now

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from taylor_votes import tally_votes  # noqa: E402  (Drew's vote tally, reused as is)

TAYLOR = "Taylor"


def public_view(case):
    """Everything an agent may see before the outcome: the case without its 'outcome'."""
    return {k: v for k, v in case.items() if k != "outcome"}


def call_text(p):
    return (f"{p['ticker']} {p['direction']} {p['expected_return_pct']:+.1f}% to ${p['forecast_usd']:g} "
            f"({p['horizon']}), {p['action']}")


def evidence_lines(p):
    """Supporting evidence, then contradicting evidence and invalidation conditions, for the tower log."""
    return (list(p["supporting_evidence"]) + [f"Against: {e}" for e in p["contradicting_evidence"]]
            + [f"Wrong if: {e}" for e in p["invalidation_conditions"]])[:8]


def taylor_tiebreak(predictions):
    """Tied vote: take the most probable non-abstaining call; if every agent abstained, the first agent."""
    live = {a: p for a, p in predictions.items() if p["action"] != "abstain"} or predictions
    return max(live, key=lambda a: (live[a]["probability"], abs(live[a]["expected_return_pct"])))


def score(prediction, entry, close):
    actual_pct = (close - entry) / entry * 100
    actual_dir = "up" if actual_pct > 0.25 else "down" if actual_pct < -0.25 else "flat"
    hit = prediction["direction"] == actual_dir
    return {"actual_direction": actual_dir, "direction_correct": hit,
            "forecast_error_usd": round(prediction["forecast_usd"] - close, 2),
            "return_error_pct": round(prediction["expected_return_pct"] - actual_pct, 2),
            "brier": round((prediction["probability"] - (1.0 if hit else 0.0)) ** 2, 4)}


def run_round(case, agents, ledger, emit=lambda event: None, run_id=None, shares=1):
    if "outcome" not in case:
        raise ValueError("case needs an 'outcome' (kept hidden until the trade is recorded)")
    run_id = run_id or f"{case['case_id']}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    names = [a.name for a in agents]
    pub = public_view(case)
    ticker, entry = pub["ticker"], pub["prior_closes_usd"][-1]
    ledger.append("case", run_id, pub)

    # 1. Research reaches the predictors.
    for i, r in enumerate(pub["research"]):
        summary = r["finding"] + (f" Uncertainty: {r['uncertainty']}" if r.get("uncertainty") else "")
        emit({"type": "research", "agent": r["agent"], "id": f"{run_id}-research-{i}", "source": r.get("source"),
              "summary": summary, "links": r.get("links") or [], "symbols": [ticker], "to": names})

    # 2. Independent predictions. Each agent sees only the public case, and each is
    #    locked in the ledger as soon as it is made, before anyone votes.
    for agent in agents:
        p = agent.predict(pub)
        p["made_at"] = utc_now()
        ledger.append("prediction", run_id, p, agent=agent.name)
        emit({"type": "prediction", "agent": agent.name, "id": f"{run_id}-{agent.name}", "symbol": ticker,
              "call": call_text(p), "confidence": p["probability"], "horizon": p["horizon"],
              "reasoning": p["summary"], "evidence": evidence_lines(p), "assumptions": p["assumptions"]})
    locked = {r["agent"]: r["data"] for r in ledger.records("prediction", run_id)}

    # 3. Reconciliation: where they agree and disagree (computed, not a model call).
    dirs = {a: p["direction"] for a, p in locked.items()}
    probs = [p["probability"] for p in locked.values()]
    reconciliation = {"directions": dirs, "unanimous": len(set(dirs.values())) == 1,
                      "probability_spread": round(max(probs) - min(probs), 2),
                      "abstaining": [a for a, p in locked.items() if p["action"] == "abstain"]}
    ledger.append("reconciliation", run_id, reconciliation)

    # 4. Votes, from the locked records only.
    votes = {}
    for agent in agents:
        others = {a: p for a, p in locked.items() if a != agent.name}
        v = agent.vote(locked[agent.name], others)
        votes[agent.name] = v
        ledger.append("vote", run_id, v, agent=agent.name)
        emit({"type": "prediction", "agent": agent.name, "id": f"{run_id}-{agent.name}", "vote": v["candidate"],
              "vote_reason": v["reason"],
              "reasoning": f"{locked[agent.name]['summary']} Vote: {v['candidate']}. {v['reason']}"})
    tally = tally_votes({a: v["candidate"] for a, v in votes.items()})
    tiebreak = tally["winner"] is None
    winner = taylor_tiebreak(locked) if tiebreak else tally["winner"]
    chosen = locked[winner]

    # 5. Taylor's simulated paper trade (no broker).
    trade = None
    trade_id = f"{run_id}-trade"
    if chosen["action"] != "abstain":
        side = "BUY" if chosen["action"] == "buy" else "SELL"
        trade = {"id": trade_id, "agent": TAYLOR, "winner": winner, "tiebreak": tiebreak, "symbol": ticker,
                 "side": side, "qty": shares, "entry_usd": entry, "mode": "simulated paper"}
        ledger.append("trade", run_id, trade, agent=TAYLOR)
        emit({"agent": TAYLOR, "id": trade_id, "status": "open", "symbol": ticker, "side": side, "qty": shares,
              "reason": f"{'Tie broken by Taylor' if tiebreak else 'Vote ' + _counts(tally)}: "
                        f"following {winner}. {chosen['summary']}",
              "research": [{"agent": r["agent"], "source": r.get("source"), "summary": r["finding"]}
                           for r in pub["research"]],
              "predictions": [{"agent": a, "call": call_text(p), "confidence": p["probability"],
                               "reasoning": p["summary"], "vote": votes[a]["candidate"]}
                              for a, p in locked.items()],
              "winner": winner, "tiebreak": tiebreak})
    else:
        ledger.append("trade", run_id, {"agent": TAYLOR, "winner": winner, "skipped": "winning call abstained"},
                      agent=TAYLOR)

    # 6. Only now reveal the outcome.
    close = float(case["outcome"]["close_usd"])
    bench = case["outcome"].get("benchmark_return_pct", 0.0)
    actual_pct = round((close - entry) / entry * 100, 2)
    outcome = {"ticker": ticker, "entry_usd": entry, "close_usd": close, "return_pct": actual_pct,
               "benchmark_return_pct": bench, "excess_return_pct": round(actual_pct - bench, 2),
               "events_after": case["outcome"].get("events_after", [])}
    pnl = None
    if trade:
        pnl = round((close - entry) * shares * (1 if trade["side"] == "BUY" else -1), 2)
        outcome["taylor_pnl_usd"] = pnl
    ledger.append("outcome", run_id, outcome)

    # 7. Each agent reviews its own locked prediction against the outcome.
    scores, reviews = {}, {}
    for agent in agents:
        own = locked[agent.name]
        scores[agent.name] = score(own, entry, close)
        r = agent.review(own, {**outcome, **scores[agent.name]})
        reviews[agent.name] = r
        ledger.append("review", run_id, {"score": scores[agent.name], **r}, agent=agent.name)
        s = scores[agent.name]
        emit({"type": "note", "agent": agent.name, "kind": "review", "symbol": ticker, "ref": trade_id,
              "text": f"{'Right' if s['direction_correct'] else 'Wrong'} direction, off ${abs(s['forecast_error_usd']):.2f}. "
                      f"{r['category'].replace('_', ' ').capitalize()}. Next: {r['improvement_hypothesis']}"})

    if trade:
        feedback = (f"{ticker} closed ${close:g} ({actual_pct:+.2f}%). Taylor {'+' if pnl >= 0 else '-'}"
                    f"${abs(pnl):.2f}. " + " ".join(
                        f"{a}: {'right' if s['direction_correct'] else 'wrong'} direction, "
                        f"off ${abs(s['forecast_error_usd']):.2f}, {reviews[a]['category'].replace('_', ' ')}."
                        for a, s in scores.items()))
        emit({"agent": TAYLOR, "id": trade_id, "status": "closed", "pnl": pnl, "feedback": feedback})

    return {"run_id": run_id, "case_id": case["case_id"], "ticker": ticker, "predictions": locked,
            "reconciliation": reconciliation, "votes": votes, "tally": tally, "winner": winner,
            "tiebreak": tiebreak, "trade": trade, "outcome": outcome, "scores": scores, "reviews": reviews}


def _counts(tally):
    return " ".join(f"{a} {n}" for a, n in tally["counts"].items() if n)
