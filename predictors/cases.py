"""Fictional practice cases. The ACME case reuses Drew's research fixture and prior closes."""
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from mock_research import acme_mock_reports  # noqa: E402


def _report(agent, ticker, ts, finding, uncertainty):
    source = "Mock Twitter (X)" if agent == "Cameron" else "Mock news outlet"
    return {"agent": agent, "ticker": ticker, "source": source, "timestamp": ts,
            "finding": finding, "uncertainty": uncertainty}


def practice_cases():
    common = {"horizon": "next session close", "benchmark": "S&P 500", "benchmark_expected_return_pct": 0.05}
    return [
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
