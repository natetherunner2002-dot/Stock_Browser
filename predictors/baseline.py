"""Shadow policy: use Clayton's existing forecast with a separate Taylor."""

from .council import RiskRules, Taylor


def decide_baseline(public_case, stats, clayton, taylor):
    """Use the same candidate and forecast, stripping news from Taylor's proposal."""
    ready, reason = clayton.screen(stats)
    decision = {"trade": False, "proposal": None, "risk_checks": [],
                "reason": reason, "direction": stats["direction"], "probability": stats["probability"]}
    if not ready:
        return decision
    proposal = taylor.propose({**public_case, "research": []}, stats)
    if proposal is None:
        return decision
    decision["proposal"] = proposal
    ballot = clayton.ballot(stats, proposal)
    decision["reason"] = ballot["reason"]
    if ballot["vote"] != "yes":
        return decision
    checks = taylor.risk_checks(proposal)
    decision["risk_checks"] = [list(check) for check in checks]
    failed = [label for label, ok in checks if not ok]
    if failed:
        decision["reason"] = "Risk check failed: " + "; ".join(failed)
        return decision
    decision["trade"] = True
    taylor.trades_today += 1
    return decision


def settle_baseline(decision, rules, outcome, council_traded):
    """Compare both policies at the same simulated open/close, counting skips as zero."""
    pnl = 0.0
    if decision["trade"]:
        fill = {**decision["proposal"], "entry_usd": outcome["open_usd"]}
        pnl = Taylor(rules=RiskRules(**rules)).pnl(fill, outcome["close_usd"])
    council = outcome["taylor_pnl_usd"] if council_traded else 0.0
    return {**decision, "baseline_pnl_usd": pnl, "council_pnl_usd": council,
            "council_minus_baseline_usd": round(council - pnl, 2),
            "basis": "paired_simulated_open_to_close_before_fees_and_api_costs"}
