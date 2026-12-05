"""Fictional practice cases. The ACME case reuses Drew's research fixture and prior closes."""
import math
import random
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from mock_research import acme_mock_reports  # noqa: E402


def _report(agent, ticker, ts, finding, uncertainty):
    source = "Mock Twitter (X)" if agent == "Cameron" else "Mock news outlet"
    return {"agent": agent, "ticker": ticker, "source": source, "timestamp": ts,
            "finding": finding, "uncertainty": uncertainty}


def price_history(closes, seed, days=60, drift_pct=0.0, vol_pct=1.5):
    """A fictional daily price history that ends with the case's prior closes.

    Built backwards from the first prior close with a seeded random walk, so it
    is the same on every run. Used by Clayton, who works from prices alone.
    """
    rng = random.Random(seed)
    back = [float(closes[0])]
    for _ in range(days - len(closes)):
        back.append(back[-1] / math.exp(rng.gauss(drift_pct, vol_pct) / 100))
    return [round(c, 2) for c in reversed(back)] + [float(c) for c in closes[1:]]


def practice_cases():
    common = {"horizon": "next session close", "benchmark": "S&P 500", "benchmark_expected_return_pct": 0.05}
    cases = [
        {**common, "case_id": "ACME", "ticker": "ACME", "prior_closes_usd": [98, 99, 100],
         "research": [asdict(r) for r in acme_mock_reports()],
         "outcome": {"close_usd": 103, "benchmark_return_pct": 0.3}},
        {**common, "case_id": "ELM", "ticker": "ELM", "prior_closes_usd": [41, 40.5, 40],
         "research": [
             _report("Cameron", "ELM", "2026-12-04T14:05:00Z",
                     "Posts say ELM's flagship launch is happening later than expected.", "Unconfirmed by ELM."),
             _report("Dillon", "ELM", "2026-12-04T14:20:00Z",
                     "A fictional outlet reports ELM confirmed the delay to next quarter.", "Size of the hit is unknown.")],
         "outcome": {"close_usd": 39, "benchmark_return_pct": 0.1}},
        {**common, "case_id": "ORIN", "ticker": "ORIN", "prior_closes_usd": [60, 61, 60.5],
         "research": [
             _report("Cameron", "ORIN", "2026-12-04T15:00:00Z",
                     "Users post that ORIN's new app has record downloads.", "Download counts are self-reported."),
             _report("Dillon", "ORIN", "2026-12-04T15:10:00Z",
                     "A fictional outlet reports a lawsuit over ORIN's app data practices.", "Damages are not stated.")],
         "outcome": {"close_usd": 61.4, "benchmark_return_pct": -0.2}},
    ]
    shapes = {"ACME": (0.15, 1.4), "ELM": (-0.1, 1.8), "ORIN": (0.0, 1.6)}  # (drift, volatility) % a day
    for c in cases:
        drift, vol = shapes[c["case_id"]]
        c["price_history_usd"] = price_history(c["prior_closes_usd"], seed=c["case_id"], drift_pct=drift, vol_pct=vol)
    return cases
