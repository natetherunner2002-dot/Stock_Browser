"""Print the complete fictional ACME run as JSON. All reviews are fixtures."""
import json

from mock_predictions import mock_run


REVIEW_NOTES = {
    "Patrick": ("Reported sellouts may overstate demand.", "Compare sellouts with inventory before estimating upside."),
    "Matthew": ("Uncertain deal terms may have received too much weight.", "Test bearish calls against a neutral baseline when terms are missing."),
    "Clayton": ("The recent uptrend matched the direction; its cause is unknown.", "Compare momentum alone with momentum plus news on unseen cases."),
}


def complete_run():
    run = mock_run()
    winner = run["tally"]["winner"]
    if winner is None:
        return run
    entry = run["prior_closes_usd"][-1]
    run["trade"] = {"agent": "Taylor", "selected_case": winner, "ticker": "ACME",
                    "shares": 1, "entry_usd": entry, "fees_usd": 0, "slippage_usd": 0}
    close = 103  # Reveal the fixture only after recording the simulated purchase.
    profit = (close - entry) * run["trade"]["shares"]
    run["trade"].update(exit_usd=close, profit_usd=profit, return_pct=100 * (close - entry) / entry)
    run["reviews"] = []
    for case in run["predictions"]:
        agent, forecast = case["agent"], case["forecast_usd"]
        hypothesis, experiment = REVIEW_NOTES[agent]
        run["reviews"].append({"agent": agent, "forecast_usd": forecast, "actual_usd": close,
                               "forecast_minus_actual_usd": forecast - close,
                               "direction_correct": (forecast > entry) == (close > entry),
                               "hypothesis": hypothesis, "adjustment_to_test": experiment})
    return run


if __name__ == "__main__":
    print(json.dumps(complete_run(), indent=2))
