"""Compare next-session return forecasts on historical FRED SP500 closes."""
import argparse
import csv
import io
import json
import math
from datetime import date
from pathlib import Path
from urllib.request import urlopen

from patrick_model import ask
from patrick_suite import direction


START = date(2025, 1, 1)
END = date(2025, 3, 31)
SOURCE = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500&cosd=2025-01-01&coed=2025-03-31"


def load_prices(text):
    records = {}
    for row in csv.DictReader(io.StringIO(text)):
        day = date.fromisoformat(row.get("observation_date") or row["DATE"])
        close = row["SP500"]
        if START <= day <= END and close not in ("", "."):
            price = float(close)
            if day in records or not math.isfinite(price) or price <= 0:
                raise ValueError(f"Invalid or duplicate close on {day}")
            records[day] = price
    return sorted(records.items())


def evaluate(prices, predict, progress=lambda n, total: None):
    # Sample every fifth eligible session using a calendar rule fixed before scoring.
    anchors = list(range(5, len(prices) - 1, 5))
    if not anchors:
        raise ValueError("CSV has too few closes in the fixed test period")
    locked = []
    for n, i in enumerate(anchors, 1):
        seq = [price for _, price in prices[i-5:i+1]]
        history = [round(100 * (b / a - 1), 6) for a, b in zip(seq, seq[1:])]
        response = predict({"past_returns_pct": history})
        forecast = response["forecast_return_pct"]
        if type(forecast) not in (int, float) or not math.isfinite(forecast):
            raise ValueError(f"Invalid forecast at case {n}")
        rationale = response.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(f"Missing rationale at case {n}")
        locked.append((i, forecast, rationale, history))
        progress(n, len(anchors))

    rows = []
    for i, forecast, rationale, history in locked:
        target, close = prices[i+1]
        actual = round(100 * (close / prices[i][1] - 1), 6)
        rows.append({"as_of": str(prices[i][0]), "target": str(target),
                     "actual_return_pct": actual, "rationale": rationale,
                     "forecasts_pct": {"patrick": forecast, "flat": 0.0, "momentum": history[-1]}})
    def metrics(name):
        pairs = [(row["forecasts_pct"][name], row["actual_return_pct"]) for row in rows]
        return {"mae_percentage_points": round(sum(abs(p-a) for p,a in pairs)/len(rows), 4),
                "direction_correct_count": sum(direction(p) == direction(a) for p,a in pairs)}
    return {"source": SOURCE, "case_count": len(rows),
            "summary": {name: metrics(name) for name in ("patrick", "flat", "momentum")},
            "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, help="Optional local FRED SP500 CSV")
    parser.add_argument("--output", type=Path, default=Path("patrick_historical_results.json"))
    parser.add_argument("--model", default="qwen2.5:7b-instruct")
    args = parser.parse_args()
    try:
        if args.csv:
            text = args.csv.read_text(encoding="utf-8-sig")
        else:
            with urlopen(SOURCE, timeout=30) as response:
                text = response.read().decode("utf-8-sig")
        result = evaluate(load_prices(text), lambda inputs: ask(
            args.model,
            "You are Patrick. Forecast the next trading session return in percent using only "
            "these five prior daily returns in chronological order. Return forecast_return_pct "
            "as a number and a short rationale. A forecast of zero means no change.",
            inputs, {"forecast_return_pct": "number", "rationale": "string"}),
            lambda n, total: print(f"Forecast {n}/{total} collected", flush=True))
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result["summary"], indent=2))
        print(f"Full report: {args.output}")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"Historical test failed: {exc}\n")
