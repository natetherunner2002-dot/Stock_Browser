"""Run the fixed ACME prediction and voting scenario offline."""
import json
from dataclasses import asdict

from mock_research import acme_mock_reports
from taylor_votes import tally_votes


def mock_run():
    social, news = acme_mock_reports()
    closes = [98, 99, 100]
    cases = [
        ("Patrick", 104, f"{social.finding} {news.finding} Together they suggest stronger demand."),
        ("Matthew", 99, f"{social.uncertainty} {news.uncertainty} Limited supply could explain the sellouts."),
        ("Clayton", 102, f"Closes rose from {closes[0]} to {closes[1]} to {closes[2]}. Momentum could continue."),
    ]
    predictions = [
        {"agent": agent, "ticker": social.ticker, "horizon": "next session close",
         "forecast_usd": price, "rationale": rationale}
        for agent, price, rationale in cases
    ]
    votes = {"Patrick": "Clayton", "Matthew": "Patrick", "Clayton": "Patrick"}
    return {"scenario": "fixed ACME mock", "research": [asdict(social), asdict(news)],
            "prior_closes_usd": closes, "predictions": predictions, "tally": tally_votes(votes)}


if __name__ == "__main__":
    print(json.dumps(mock_run(), indent=2))
