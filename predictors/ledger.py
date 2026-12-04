"""Append-only, hash-chained record of predictions, votes, trades, outcomes and reviews.

Each line of the JSONL file holds one record and the SHA-256 of the previous
record, so editing or deleting an earlier prediction breaks verify(). Records
are only ever appended; there is no update or delete.
"""
import copy
import hashlib
import json
import os
from datetime import datetime, timezone

GENESIS = "0" * 64


class LedgerError(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Ledger:
    def __init__(self, path=None):
        """path=None keeps the ledger in memory (tests); otherwise appends to that JSONL file."""
        self.path = path
        self._records = []
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self._records = [json.loads(line) for line in f if line.strip()]
            self.verify()

    def append(self, kind, run_id, data, agent=None):
        body = {"seq": len(self._records), "kind": kind, "run_id": run_id, "agent": agent,
                "recorded_at": utc_now(), "data": copy.deepcopy(data),
                "prev_hash": self._records[-1]["hash"] if self._records else GENESIS}
        record = {**body, "hash": _digest(body)}
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        self._records.append(record)
        return copy.deepcopy(record)

    def records(self, kind=None, run_id=None, agent=None):
        return [copy.deepcopy(r) for r in self._records
                if (kind is None or r["kind"] == kind) and (run_id is None or r["run_id"] == run_id)
                and (agent is None or r["agent"] == agent)]

    def verify(self):
        prev = GENESIS
        for i, r in enumerate(self._records):
            body = {k: v for k, v in r.items() if k != "hash"}
            if r.get("seq") != i or r.get("prev_hash") != prev or _digest(body) != r.get("hash"):
                raise LedgerError(f"ledger record {i} was altered or is out of order")
            prev = r["hash"]
        return True
