"""Compare Patrick with a flat-price baseline on fictional, held-out cases."""
import argparse
import json
import math
from pathlib import Path

from patrick_model import ask


CASES = [
    ("ALTO", [48, 49, 50], "Two independent distributors confirmed larger repeat orders.", 52),
    ("BRIM", [76, 77, 80], "A regulator publicly ordered a temporary stop to shipments.", 76),
    ("COVE", [31, 32, 32], "A viral post alleges a deal. The company says no deal was signed.", 32),
    ("DUNE", [105, 103, 100], "A delayed product cleared its final required inspection.", 101),
    ("ELM", [39, 40, 40], "A product launch was confirmed. The market had expected an earlier launch.", 39),
    ("FARO", [62, 62, 62], "A routine leadership announcement reiterated existing guidance.", 62),
]


def direction(delta):
    return (delta > 0) - (delta < 0)


def evaluate(predict, cases=CASES):
    # Lock all forecasts before any outcomes are scored.
    forecasts = []
    for ticker, closes, report, _ in cases:
        response = predict({"ticker": ticker, "closes_usd": closes, "report": report})
        forecast = response["forecast_usd"]
        if type(forecast) not in (float, int) or not math.isfinite(forecast) or forecast <= 0:
            raise ValueError(f"{ticker}: invalid forecast")
        if not isinstance(response.get("rationale"), str) or not response["rationale"].strip():
            raise ValueError(f"{ticker}: missing rationale")
        forecasts.append(response)

    rows = []
    for (ticker, closes, _, actual), prediction in zip(cases, forecasts):
        last = closes[-1]
        forecast = prediction["forecast_usd"]
        rows.append({"ticker": ticker, **prediction, "actual_usd": actual,
                     "flat_forecast_usd": last, "patrick_absolute_error_usd": abs(forecast - actual),
                     "flat_absolute_error_usd": abs(last - actual),
                     "patrick_direction_correct": direction(forecast - last) == direction(actual - last),
                     "flat_direction_correct": last == actual})
    n = len(rows)
    return {"cases": rows, "summary": {"case_count": n, **{
        agent: {"mae_usd": round(sum(row[f"{agent}_absolute_error_usd"] for row in rows) / n, 4),
                "direction_correct_count": sum(row[f"{agent}_direction_correct"] for row in rows)}
        for agent in ("patrick", "flat")}}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen2.5:7b-instruct")
    parser.add_argument("--output", type=Path, help="Optional path for the JSON report")
    args = parser.parse_args()
    try:
        results = evaluate(lambda data: ask(
            args.model, "You are Patrick. Forecast the next closing price for this fictional case "
            "using only the supplied evidence. Return a numeric forecast_usd and a brief rationale.",
            data, {"forecast_usd": "number", "rationale": "string"}))
        output = json.dumps(results, indent=2)
        if args.output:
            args.output.write_text(output + "\n", encoding="utf-8")
        print(output)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"Patrick suite failed: {exc}\n")
