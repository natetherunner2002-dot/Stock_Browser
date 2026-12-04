"""Send Drew's mock research reports (examples/mock_research.py) to the Agent Towers page.

Each report lights a blue window on Cameron's or Dillon's tower, and the page
shows the finding, its source and its uncertainty.

    TOWERS_URL=https://agent-towers.onrender.com/events TOWERS_KEY=<WRITE_KEY> python3 examples/send_mock_research.py

Without TOWERS_URL it sends to the desktop app on this computer.
"""
import json
import sys
import urllib.error
import urllib.request
from dataclasses import asdict

from mock_research import acme_mock_reports
from towers_client import TOWERS_KEY, TOWERS_URLS


def to_event(report):
    r = asdict(report)
    summary = r["finding"] + (f" Uncertainty: {r['uncertainty']}" if r.get("uncertainty") else "")
    return {
        "type": "research",
        "agent": r["agent"],
        "id": f"{r['agent']}-{r['ticker']}-{r['timestamp']}",
        "source": r["source"],
        "summary": summary,
        "symbols": [r["ticker"]],
    }


def main():
    events = [to_event(r) for r in acme_mock_reports()]
    headers = {"Content-Type": "application/json"}
    if TOWERS_KEY:
        headers["Authorization"] = "Bearer " + TOWERS_KEY
    failed = 0
    for url in TOWERS_URLS:
        req = urllib.request.Request(url, data=json.dumps(events).encode(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as res:  # a sleeping free server can take ~1 min to wake
                print(f"{url}: {json.loads(res.read()).get('accepted', 0)} of {len(events)} reports accepted")
        except urllib.error.HTTPError as e:
            failed += 1
            hint = " (check TOWERS_KEY)" if e.code == 401 else ""
            print(f"{url}: refused with HTTP {e.code}{hint}")
        except Exception as e:
            failed += 1
            print(f"{url}: could not connect ({e})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
