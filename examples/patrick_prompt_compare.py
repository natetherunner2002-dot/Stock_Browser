"""Compare two Patrick prompts on identical fictional cases."""
import argparse
import json
from pathlib import Path

from patrick_model import ask
from patrick_suite import evaluate


CASES = [
    ("MIRA", [47, 49, 50], "The expected April launch happened in March.", 52),
    ("NOVA", [76, 78, 80], "The launch happened in April, matching public expectations.", 80),
    ("ORIN", [44, 45, 46], "The launch went ahead in June. Analysts had expected April.", 44),
    ("PAVE", [23, 24, 25], "An inspection passed on schedule. Analysts had already expected approval.", 25),
    ("QUAY", [58, 59, 60], "The company reported 8% growth. Analysts had expected 12%.", 57),
    ("RILL", [91, 90, 89], "Guidance was cut 3%. Analysts had expected a 10% cut.", 91),
    ("SOLA", [65, 65, 65], "A trade blog reports a new contract. No prior expectation is documented.", 65),
    ("TERN", [38, 39, 40], "The launch came early, but initial capacity was half the expected level.", 39),
    ("VANTA", [70, 71, 72], "The company announced a deal with a new distributor. Analysts did not expect a deal.", 74),
]

CURRENT = (
    "You are Patrick. Forecast the next closing price for this fictional case "
    "using only the supplied evidence. Return a numeric forecast_usd and a brief rationale."
)
EXPECTATIONS = CURRENT + (
    " Compare what happened with what the market was already expecting. "
    "If expectations are unknown, say so. If the evidence is mixed, weigh both sides."
)
FIELDS = {"forecast_usd": "number", "rationale": "string"}


def compare(call):
    locked = {"current": {}, "expectations": {}}
    for index, (ticker, closes, report, _) in enumerate(CASES):
        inputs = {"ticker": ticker, "closes_usd": closes, "report": report}
        variants = [("current", CURRENT), ("expectations", EXPECTATIONS)]
        if index % 2:
            variants.reverse()
        for label, prompt in variants:
            locked[label][ticker] = call(prompt, inputs)

    results = {
        label: evaluate(lambda data: forecasts[data["ticker"]], CASES)
        for label, forecasts in locked.items()
    }
    pairs = list(zip(results["current"]["cases"], results["expectations"]["cases"]))
    return {
        "summary": {
            "case_count": len(CASES),
            "current": results["current"]["summary"]["patrick"],
            "expectations": results["expectations"]["summary"]["patrick"],
            "flat": results["current"]["summary"]["flat"],
            "expectations_closer": sum(b["patrick_absolute_error_usd"] < a["patrick_absolute_error_usd"] for a, b in pairs),
            "current_closer": sum(a["patrick_absolute_error_usd"] < b["patrick_absolute_error_usd"] for a, b in pairs),
            "equal_error": sum(a["patrick_absolute_error_usd"] == b["patrick_absolute_error_usd"] for a, b in pairs),
        },
        "cases": [{"ticker": a["ticker"], "current": a, "expectations": b} for a, b in pairs],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen2.5:7b-instruct")
    parser.add_argument("--output", type=Path, default=Path("patrick_prompt_results.json"))
    args = parser.parse_args()
    try:
        result = compare(lambda prompt, inputs: ask(args.model, prompt, inputs, FIELDS))
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result["summary"], indent=2))
        print(f"Full report: {args.output}")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"Prompt comparison failed: {exc}\n")
