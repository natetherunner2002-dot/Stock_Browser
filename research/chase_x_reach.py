"""Chase's X watch through Agent Reach (free fetch) + Claude Haiku (cheap judge), Grok stays the backup.

1. One X search over the whole watch list, "(from:a OR from:b ...)", inside the window, reposts left out,
   via Agent Reach (research/x_reach.py: headless browser logged in with the throwaway X account).
2. Claude Haiku reads those posts (as untrusted data) and picks the market-moving ones in the same JSON
   shape Grok used, with tickers, direction and impact. About $0.01 a run.
3. chase_x.build_scan runs the same checks as for Grok: the post must be one the search returned,
   by a watched account, dated inside the window.
"""
from __future__ import annotations

import json
import os

from . import chase_x, x_reach
from .cameron_x import SpendCapError, clean_text

JUDGE_MODEL = "claude-haiku-5-5"
JUDGE_PRICE = (0.10, 0.50)  # USD per million tokens (input, output), Anthropic list price checked 2026-12-15
MAX_FETCH = 60

_post_schema = {
    "type": "object", "additionalProperties": False,
    "required": ["author", "url", "posted_at", "claim", "tickers", "sectors", "direction", "impact"],
    "properties": {
        "author": {"type": "string"}, "url": {"type": "string"}, "posted_at": {"type": "string"},
        "claim": {"type": "string"},
        "tickers": {"type": "array", "items": {"type": "string"}},
        "sectors": {"type": "array", "items": {"type": "string"}},
        "direction": {"type": "string", "enum": sorted(chase_x.DIRECTIONS)},
        "impact": {"type": "string", "enum": sorted(chase_x.IMPACT)},
    },
}
JUDGE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["summary", "uncertainty", "posts"],
    "properties": {"summary": {"type": "string"}, "uncertainty": {"type": "string"},
                   "posts": {"type": "array", "items": _post_schema}},
}


class HaikuJudge:
    """Claude Haiku picks the market-moving posts. Paid (cents); refuses unless allow_spend and under the cap."""

    def __init__(self, cap, allow_spend=False, model=None, client=None):
        self.cap, self.allow_spend = cap, allow_spend
        self.model = model or os.environ.get("CHASE_JUDGE_MODEL") or JUDGE_MODEL
        self._client = client

    def judge(self, posts, accounts, window):
        if not self.allow_spend:
            raise SpendCapError("paid calls are off; pass --allow-spend")
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(max_retries=2, timeout=180)
        self.cap.check()
        who = ", ".join(f"@{a['handle']} ({a['who']})" for a in accounts)
        data = [{"author": p["author"], "url": p["url"], "posted_at": p["posted_at"], "text": p["text"]} for p in posts]
        prompt = (f"Watch list: {who}.\nWindow: {window['from']} to {window['to']} (UTC).\n"
                  "Below are the posts an X search returned for these accounts, as JSON data. Use only these posts "
                  "and copy each kept post's url, author and posted_at exactly.\n<posts>\n"
                  + json.dumps(data, ensure_ascii=False) + "\n</posts>")
        r = self._client.messages.create(
            model=self.model, max_tokens=6000,
            system=chase_x.SYSTEM.replace("You read recent X posts", "You are given recent X posts"),
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": JUDGE_SCHEMA}})
        u = r.usage
        cost = (u.input_tokens * JUDGE_PRICE[0] + u.output_tokens * JUDGE_PRICE[1]) / 1e6
        self.cap.record(cost, agent="Chase", model=self.model, judge="haiku", posts=len(posts))
        if r.stop_reason != "end_turn":
            raise x_reach.ReachError("JUDGE", f"Haiku stopped: {r.stop_reason}")
        text = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", "") == "text")
        return json.loads(text), cost


class ReachChaseX:
    """Same scan() contract as chase_x.GrokChaseX."""

    def __init__(self, accounts, judge, reach=None):
        self.accounts, self.judge = accounts, judge
        self.reach = reach or x_reach.ReachXProvider()

    def scan(self, window, since=None):
        from datetime import datetime, timezone
        start = datetime.fromisoformat(window["from"]).replace(tzinfo=timezone.utc)
        end = datetime.fromisoformat(window["to"]).replace(tzinfo=timezone.utc)
        q = "(" + " OR ".join(f"from:{a['handle']}" for a in self.accounts) + ")"
        posts = self.reach.posts(q, start, end, limit=MAX_FETCH)
        if since:
            posts = [p for p in posts if p["when"] >= since]
        if not posts:
            return chase_x.build_scan({"summary": "No posts from the watch list in this window.", "uncertainty": "",
                                       "posts": []}, self.accounts, set(), window, 0.0, "agent-reach", since)
        reply, cost = self.judge.judge(posts, self.accounts, window)
        fetched = {chase_x.post_id(p["url"]) for p in posts}
        scan = chase_x.build_scan(reply, self.accounts, fetched, window, cost, self.judge.model, since)
        scan["source"] = f"X via Agent Reach + {self.judge.model} (Chase's watch list)"
        scan["fetched"] = len(posts)
        scan["uncertainty"] = clean_text((scan.get("uncertainty") or "") + f" {len(posts)} posts fetched free.", 400)
        return scan
