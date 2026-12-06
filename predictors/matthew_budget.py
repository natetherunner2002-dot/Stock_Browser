"""Atomically reserve Matthew's worst-case cost before each paid request."""

import base64
import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

from .claude_provider import SpendCapError

MICROS_PER_DOLLAR = 1_000_000
RUN_CAP = 500_000
DAY_CAP = 1_500_000
BRANCH = "matthew-budget"
URL = "https://api.github.com/repos/natetherunner2002-dot/Stock_Browser/contents/matthew-budget.json"
NY = ZoneInfo("America/New_York")


def add_reservation(ledger, session, day, micros):
    """Combine runs for the day and keep the run ceiling across retries and midnight."""
    if ledger.get("version") != 1 or type(micros) is not int or micros <= 0:
        raise SpendCapError("Invalid Matthew budget state or reservation.")
    days, runs = ledger["days"], ledger["runs"]
    today_total = days.get(day, 0)
    run_total = runs.get(session, {}).get("micros", 0)
    if any(type(value) is not int or value < 0 for value in (today_total, run_total)):
        raise SpendCapError("Invalid Matthew budget totals.")
    if run_total + micros > RUN_CAP:
        raise SpendCapError("Matthew's $0.50 run ceiling would be exceeded.")
    if today_total + micros > DAY_CAP:
        raise SpendCapError("Matthew's $1.50 New York daily ceiling would be exceeded.")
    days[day] = today_total + micros
    runs[session] = {"micros": run_total + micros, "last_day": day}
    cutoff = (datetime.fromisoformat(day).date() - timedelta(days=32)).isoformat()
    return {"version": 1, "days": {d: total for d, total in days.items() if d >= cutoff},
            "runs": {s: entry for s, entry in runs.items() if entry["last_day"] >= cutoff}}


class MatthewBudget:
    def __init__(self, token=None, session=None, clock=None):
        self.token = token or os.environ.get("MATTHEW_BUDGET_TOKEN")
        self.session = session or os.environ.get("GITHUB_RUN_ID") or uuid4().hex
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", self.session):
            raise SpendCapError("Invalid Matthew budget session.")
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def request(self, method, payload=None):
        req = Request(URL + ("?ref=" + BRANCH if method == "GET" else ""), method=method,
                      data=None if payload is None else json.dumps(payload).encode(),
                      headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                               "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=12) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, None
        except (URLError, TimeoutError, ValueError) as error:
            raise SpendCapError("Matthew budget service did not confirm the reservation.") from error

    def reserve(self, micros):
        if not self.token:
            raise SpendCapError("Matthew requires access to the shared budget ledger before any paid call.")
        for _ in range(6):
            status, current = self.request("GET")
            if status == 404:
                ledger = {"version": 1, "days": {}, "runs": {}}
            elif status == 200:
                try:
                    ledger = json.loads(base64.b64decode(current["content"]))
                except (KeyError, ValueError, TypeError) as error:
                    raise SpendCapError("Cannot read the shared Matthew budget ledger.") from error
            else:
                raise SpendCapError(f"Cannot read the shared Matthew budget ledger (HTTP {status}).")
            try:
                day = self.clock().astimezone(NY).date().isoformat()
                updated = add_reservation(ledger, self.session, day, micros)
                payload = {"message": "Reserve Matthew API budget", "branch": BRANCH,
                           "content": base64.b64encode(json.dumps(updated).encode()).decode()}
                if status == 200:
                    payload["sha"] = current["sha"]
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                raise SpendCapError("Invalid shared Matthew budget ledger.") from error
            status, _ = self.request("PUT", payload)
            if status in (200, 201):
                return
            if status not in (409, 422):
                raise SpendCapError(f"Cannot reserve the shared Matthew budget (HTTP {status}).")
        raise SpendCapError("Could not safely reserve the shared Matthew budget after concurrent updates.")
