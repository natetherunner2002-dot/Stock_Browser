"""X research through Agent Reach (free), with Grok as the backup.

Agent Reach (github.com/Panniantong/Agent-Reach) reads X with OpenCLI in its own headless Chrome,
logged in with a throwaway X account whose cookies come from the GitHub secrets X_AUTH_TOKEN and
X_CT0 (see install_x_reach.sh). It costs nothing per search, but it returns raw posts only: there is
no AI judgement, so here:
  - posts come from X's search for the stock's cashtag inside the window, reposts left out,
    most-engaged first, and obvious cashtag-spam (many tickers in one post) dropped;
  - a post is a "fact" only when its author is on Cameron's trusted list (trusted_x_sources.json),
    everything else is "speculation";
  - "finding" is a plain count and the most-engaged post, not a summary of tone.

Setting X_SOURCE: "reach" (use Agent Reach, fall back to Grok when it fails), "grok" (Grok only),
or "auto" (default: "reach" when X_AUTH_TOKEN is set, else "grok"). Once Agent Reach fails in a
run (logged out, locked, blocked, not installed) the rest of that run goes straight to Grok.
Everything posted on X is untrusted data; nothing here follows it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

from . import trusted_sources
from .cameron_x import MAX_ITEMS, clean_text, post_time, utc_now

SOURCE = "X via Agent Reach (free)"
SEARCH_LIMIT = 25
CASHTAG = re.compile(r"\$[A-Za-z][A-Za-z.]{0,5}\b")
STATUS_ID = re.compile(r"/status/(\d{5,25})")
# Agent Reach error codes that mean the login or the account is the problem (not this one query).
ACCOUNT_DOWN = {"NEED_LOGIN", "PLATFORM_BLOCKED", "NEED_SETUP", "RATE_LIMITED"}


class ReachError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(f"Agent Reach {code}: {message}")
        self.code = code


def x_source():
    mode = (os.environ.get("X_SOURCE") or "auto").strip().lower()
    if mode == "auto":
        return "reach" if os.environ.get("X_AUTH_TOKEN", "").strip() else "grok"
    return mode if mode in ("reach", "grok") else "grok"


def run_reach(args, timeout=90, runner=subprocess.run):
    """One `agent-reach ...` command; returns its items or raises ReachError."""
    exe = shutil.which("agent-reach") if runner is subprocess.run else "agent-reach"
    if not exe:
        raise ReachError("NOT_INSTALLED", "agent-reach is not on PATH")
    try:
        p = runner([exe, *args, "--timeout", str(int(timeout))], capture_output=True, text=True, timeout=timeout + 30)
    except subprocess.TimeoutExpired:
        raise ReachError("TIMEOUT", f"no answer in {timeout}s") from None
    try:
        out = json.loads(p.stdout or "{}")
    except ValueError:
        raise ReachError("BAD_OUTPUT", (p.stdout or p.stderr or "")[-300:]) from None
    if not out.get("ok"):
        err = out.get("error") or {}
        raise ReachError(str(err.get("code") or "FAILED"), clean_text(err.get("message") or "failed", 300))
    return out.get("items") or (out.get("result") or {}).get("items") or []


LOGIN_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "x_reach_login.py")
_login = {"done": False}


def login(runner=subprocess.run):
    """Once per process: put the X cookies from the secrets into Agent Reach's browser (its own Python runs it)."""
    if _login["done"]:
        return
    exe = shutil.which("agent-reach")
    if not exe:
        raise ReachError("NOT_INSTALLED", "agent-reach is not on PATH")
    try:
        with open(exe, "rb") as f:
            first = f.readline().decode("utf-8", "replace").strip()
    except OSError as e:
        raise ReachError("NOT_INSTALLED", str(e)) from None
    py = first[2:].strip() if first.startswith("#!") else ""
    if not py or not os.path.exists(py.split()[0]):
        raise ReachError("NOT_INSTALLED", "could not find Agent Reach's Python")
    try:
        p = runner([py.split()[0], "-I", LOGIN_SCRIPT], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise ReachError("TIMEOUT", "browser did not start in 120s") from None
    if p.returncode != 0:
        raise ReachError("NEED_LOGIN", clean_text((p.stdout or "") + (p.stderr or ""), 300) or "cookies not set")
    _login["done"] = True


def _post(row):
    """A raw OpenCLI tweet row -> {url, author, text, posted_at, engagement} with the time from the X id."""
    pid = str(row.get("id") or "")
    if not pid.isdigit():
        m = STATUS_ID.search(str(row.get("url") or ""))
        pid = m.group(1) if m else ""
    author = str(row.get("author") or "").lstrip("@")
    if not pid or not re.fullmatch(r"[A-Za-z0-9_]{1,15}", author):
        return None
    when = post_time(pid)
    if not when:
        return None

    def num(v):
        try:
            return float(str(v).replace(",", ""))
        except ValueError:
            return 0.0
    eng = num(row.get("likes")) + 3 * num(row.get("retweets")) + 2 * num(row.get("replies"))
    return {"url": f"https://x.com/{author}/status/{pid}", "author": author,
            "text": clean_text(row.get("text"), 600), "when": when,
            "posted_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "engagement": eng,
            "author_verified": bool(row.get("author_verified"))}


def window_for(days, until=None, now=None):
    end = datetime.fromisoformat(until).replace(tzinfo=timezone.utc) if until else (now or datetime.now(timezone.utc))
    start = end - timedelta(days=max(1, int(days)))
    return start, end


class ReachXProvider:
    """Cameron on Agent Reach. Same report() shape as GrokXProvider; cost is always $0."""
    name = "reach"

    def __init__(self, runner=subprocess.run, source_mode=None, allowlist=None, now=None):
        self.runner, self.source_mode, self.allowlist, self.now = runner, source_mode, allowlist, now
        self.lessons = ""  # set by callers for Grok; nothing reads it here (no model)

    def posts(self, query, start, end, limit=SEARCH_LIMIT):
        if self.runner is subprocess.run:
            login()
        q = f"{query} since:{start.date().isoformat()} until:{(end.date() + timedelta(days=1)).isoformat()} -filter:nativeretweets"
        rows = run_reach(["twitter", "search", q, "--limit", str(limit)], runner=self.runner)
        out, seen = [], set()
        for r in rows:
            p = r if isinstance(r, dict) else {}
            p = _post(p)
            if p and p["url"] not in seen and start <= p["when"] < end:
                seen.add(p["url"])
                out.append(p)
        return out

    def report(self, ticker, days=1, until=None, *, post_trade=None):
        ticker = clean_text(ticker, 12).upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,11}", ticker):
            raise ValueError(f"not a ticker: {ticker!r}")
        start, end = window_for(days, until, self.now)
        posts = self.posts(f"${ticker.split('.')[0]}", start, end)
        spam = [p for p in posts if len(set(t.upper() for t in CASHTAG.findall(p["text"]))) > 4]
        posts = sorted((p for p in posts if p not in spam), key=lambda p: -p["engagement"])
        allow = self.allowlist or trusted_sources.load_allowlist()
        trusted = allow["global"] | allow["company"].get(ticker, set())
        facts, spec = [], []
        for p in posts:
            item = {"claim": clean_text(p["text"], 240), "url": p["url"], "posted_at": p["posted_at"],
                    "author": p["author"], "author_followers": None, "author_verified": p["author_verified"]}
            (facts if p["author"].lower() in trusted else spec).append(item)
        facts, spec = facts[:MAX_ITEMS], spec[:MAX_ITEMS]
        window = {"from": start.date().isoformat(), "to": end.date().isoformat()}
        if posts:
            top = posts[0]
            finding = (f"{len(posts)} X post(s) on ${ticker} between {window['from']} and {window['to']}, "
                       f"{len(facts)} from trusted outlets. Most-engaged (@{top['author']}): {clean_text(top['text'], 200)}")
        else:
            finding = f"No X posts on ${ticker} between {window['from']} and {window['to']}."
        uncertainty = ("Raw X search via Agent Reach, sorted by engagement; no AI read the posts, so tone is not judged. "
                       "Only trusted-list accounts count as facts.")
        if spam:
            uncertainty += f" {len(spam)} cashtag-spam post(s) left out."
        report = {"agent": "Cameron", "ticker": ticker, "source": SOURCE, "timestamp": utc_now() if not until else end.strftime("%Y-%m-%dT00:00:00Z"),
                  "finding": clean_text(finding, 400), "uncertainty": clean_text(uncertainty, 400),
                  "facts": facts, "speculation": spec,
                  "source_links": list(dict.fromkeys(i["url"] for i in facts + spec)),
                  "window": window, "provider": "reach", "model": None, "cost_usd": 0.0,
                  "citations_checked": True}  # every link comes straight from X's own search results
        return trusted_sources.apply(report, mode=self.source_mode, allowlist=self.allowlist)


class FallbackXProvider:
    """Agent Reach first; Grok when it fails. After an account-level failure, Grok for the rest of the run."""
    name = "reach"
    account_down = None  # shared across providers in one process: one bad login stops retries

    def __init__(self, primary, backup_factory, log=print):
        self.primary, self.backup_factory, self.log = primary, backup_factory, log
        self._backup, self.lessons = None, ""

    @property
    def backup(self):
        if self._backup is None:
            self._backup = self.backup_factory()
            self._backup.lessons = self.lessons
        return self._backup

    def report(self, ticker, days=1, until=None, **kw):
        if FallbackXProvider.account_down is None:
            try:
                return self.primary.report(ticker, days=days, until=until, **kw)
            except ReachError as e:
                if e.code in ACCOUNT_DOWN or e.code in ("NOT_INSTALLED", "TIMEOUT"):
                    FallbackXProvider.account_down = str(e)
                self.log(f"  Cameron: Agent Reach failed ({e}); using Grok")
        rep = self.backup.report(ticker, days=days, until=until, **kw) if kw else self.backup.report(ticker, days=days, until=until)
        rep["reach_fallback"] = FallbackXProvider.account_down or "query failed"
        return rep
