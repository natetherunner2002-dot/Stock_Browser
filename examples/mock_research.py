"""Produce the research handoff for the fictional ACME mock run."""

import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class MockObservation:
    ticker: str
    timestamp: str
    finding: str
    uncertainty: str


@dataclass(frozen=True)
class ResearchReport:
    agent: str
    ticker: str
    source: str
    timestamp: str
    finding: str
    uncertainty: str


def cameron_report(observation: MockObservation) -> ResearchReport:
    """Turn a mock social media observation into Cameron's report."""
    return ResearchReport(agent="Cameron", source="Mock Twitter (X)", **asdict(observation))


def dillon_report(observation: MockObservation) -> ResearchReport:
    """Turn a mock news observation into Dillon's report."""
    return ResearchReport(agent="Dillon", source="Mock news outlet", **asdict(observation))


def acme_mock_reports() -> list[ResearchReport]:
    return [
        cameron_report(
            MockObservation(
                ticker="ACME",
                timestamp="2026-12-04T14:00:00Z",
                finding="Several retailers posted that ACME's new product sold out in its first weekend.",
                uncertainty="The reports are anecdotal.",
            )
        ),
        dillon_report(
            MockObservation(
                ticker="ACME",
                timestamp="2026-12-04T14:10:00Z",
                finding="A fictional news outlet reports that ACME announced a new distribution deal.",
                uncertainty="The financial terms are unknown.",
            )
        ),
    ]


if __name__ == "__main__":
    print(json.dumps([asdict(report) for report in acme_mock_reports()], indent=2))
