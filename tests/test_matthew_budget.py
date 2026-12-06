import base64
import json
import unittest
from datetime import datetime
from unittest.mock import patch

from predictors.claude_provider import SpendCapError
from predictors.matthew_budget import MatthewBudget, add_reservation


def empty():
    return {"version": 1, "days": {}, "runs": {}}


def response(ledger):
    return {"sha": "fixture", "content": base64.b64encode(json.dumps(ledger).encode()).decode()}


class MatthewBudgetTests(unittest.TestCase):
    def test_run_limit_is_inclusive_and_follows_run_across_midnight(self):
        state = add_reservation(empty(), "one", "2026-12-06", 499_999)
        state = add_reservation(state, "one", "2026-12-07", 1)
        with self.assertRaisesRegex(SpendCapError, r"\$0\.50"):
            add_reservation(state, "one", "2026-12-07", 1)

    def test_manual_and_scheduled_runs_share_daily_limit(self):
        state = empty()
        for session in ("morning", "manual", "historical"):
            state = add_reservation(state, session, "2026-12-06", 500_000)
        with self.assertRaisesRegex(SpendCapError, r"\$1\.50"):
            add_reservation(state, "extra", "2026-12-06", 1)
        add_reservation(state, "extra", "2026-12-07", 1)

    def test_conflict_reloads_latest_budget_before_deciding(self):
        clock = lambda: datetime.fromisoformat("2026-12-07T03:00:00+00:00")
        budget = MatthewBudget(token="fixture", session="manual", clock=clock)
        state = empty()
        for session in ("scheduled", "earlier", "historical"):
            state = add_reservation(state, session, "2026-12-06", 500_000)
        with patch.object(budget, "request", side_effect=[(200, response(empty())), (409, None),
                                                        (200, response(state))]) as request:
            with self.assertRaisesRegex(SpendCapError, "New York daily"):
                budget.reserve(1)
            self.assertEqual(request.call_count, 3)

    def test_missing_shared_token_refuses_paid_reservation(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(SpendCapError, "shared budget ledger"):
                MatthewBudget().reserve(1)
