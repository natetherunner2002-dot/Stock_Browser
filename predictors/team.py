"""The team board: Taylor leads, the team shares one task list per day, and agents message each other directly.

Modeled on Claude Code's agent teams (a team lead, a shared task list that teammates claim from, and
teammates that message each other by name instead of only reporting back in a fixed order). Our agents are
plain Python on GitHub Actions, so this applies the ideas, not the CLI feature:

1. Lead. Taylor (plain code, free) opens the day's board, puts each candidate stock on it as a triage task,
   and decides which ones become council tasks. He never spends money himself.
2. Shared task list. board/<YYYY-MM-DD>.json in the records folder. Tasks are pending, claimed or done; a
   council task is blocked until its triage task is done. Claims take a file lock, so the 7:07 AM round
   and the all-day watch can share one board without both working the same stock. Every claim and
   finding is posted to the "Team board" chat room on Towers. (The all-day watch's own check that a
   stock had no round yet today still applies; its councils are added to the same board.)
3. Free teammates first, in parallel. Dillon (news), Clayton (numbers) and the setup checker each claim
   triage tasks from the board at the same time. The quality gate (the board's version of a
   TaskCompleted hook) unblocks a paid council only for a tested setup (gap-and-go, breakout) or real
   single-stock news, plus EXPLORE_SLOTS practice rounds so the team keeps learning on quiet days.
   Before this, the top 3 of the scan always went to the paid council, and filler picks with neither
   a setup nor news were voted down 3-0 every time (Dec 9, 11, 14).
4. Researchers split the work. Dillon claims the research on stocks that have headlines; Cameron (Grok,
   paid) claims only the ones Dillon has nothing on, instead of both covering every stock.
5. Direct messages. After Patrick and Matthew lock their cases, each sends his main point or worry to
   the teammate who can check it for free: news questions to Dillon, everything else to Clayton. The
   answers go into the round's chat, which Patrick and Matthew read before they debate and vote. No new
   model calls.

TEAM_MODE=off (env) turns all of it off and the rounds run exactly as before.
"""
import fcntl
import hashlib
import json
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from .intraday import big_news_words
from .ledger import utc_now
from .setups import BREAKDOWN, BREAKOUT, GAP_AND_GO

LEAD = "Taylor"
BOARD_SIZE = 12      # candidates the free teammates triage each morning
EXPLORE_SLOTS = 1    # practice councils on stocks with no setup and no news (keeps the training going)
TRIAGERS = ("Dillon", "Clayton", "Setups")
PRIORITY = {GAP_AND_GO: 30, BREAKOUT: 20, BREAKDOWN: 15, "news": 10, "explore": 0}
_NEWS_TOPIC = re.compile(r"news|headline|earning|guidance|report|announce|catalyst|analyst|upgrade|downgrade|"
                         r"lawsuit|fda|deal|merger|acqui|ceo|sec\b|investigat|contract|launch|tariff", re.I)


def enabled():
    return os.environ.get("TEAM_MODE", "on").strip().lower() not in ("off", "0", "false", "no")


# ---------------------------------------------------------------- the shared task list

class TeamBoard:
    """One day's shared task list. Safe to use from threads and from two workflow runs at once."""

    def __init__(self, root, day, emit=lambda event: None, chat=None):
        self.path = Path(root) / "board" / f"{day}.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.day, self.emit, self.chat = day, emit, chat
        # The lock lives outside the records folder so it is never committed with them.
        self._lockfile = Path(tempfile.gettempdir()) / f"team-board-{hashlib.sha1(str(self.path.resolve()).encode()).hexdigest()[:12]}.lock"

    @contextmanager
    def _locked(self):
        with open(self._lockfile, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                board = json.loads(self.path.read_text()) if self.path.exists() else {"day": self.day, "tasks": []}
                yield board
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(board, indent=1))
                tmp.replace(self.path)
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def tasks(self):
        return json.loads(self.path.read_text())["tasks"] if self.path.exists() else []

    def _say(self, agent, text, to=None, kind="board"):
        if self.chat:
            self.chat.post(agent, text, to=to, kind=kind)

    def add(self, kind, ticker, priority=0, blocked_by=None, run=None, **data):
        """A new task; returns its id. A ticker gets one task of each kind per run (morning or watch)."""
        with self._locked() as board:
            for t in board["tasks"]:
                if (t["kind"] == kind and t["ticker"] == ticker and t.get("run") == run
                        and t.get("checker") == data.get("checker")):
                    return t["id"]
            tid = f"{kind}-{ticker}-{len(board['tasks']) + 1}"
            board["tasks"].append({"id": tid, "kind": kind, "ticker": ticker, "priority": priority, "run": run,
                                   "status": "pending", "owner": None, "blocked_by": list(blocked_by or []),
                                   "created_at": utc_now(), "notes": [], **data})
        return tid

    def claim(self, agent, kind=None, task_id=None, **match):
        """Claim the best unblocked pending task (or a named one) whose fields equal `match`; None when there is
        nothing to take."""
        with self._locked() as board:
            done = {t["id"] for t in board["tasks"] if t["status"] == "done"}
            free = [t for t in board["tasks"]
                    if t["status"] == "pending" and set(t["blocked_by"]) <= done
                    and (kind is None or t["kind"] == kind) and (task_id is None or t["id"] == task_id)
                    and all(t.get(k) == v for k, v in match.items())]
            if not free:
                return None
            task = max(free, key=lambda t: t["priority"])
            task.update(status="claimed", owner=agent, claimed_at=utc_now())
            return dict(task)

    def note(self, task_id, agent, text):
        with self._locked() as board:
            for t in board["tasks"]:
                if t["id"] == task_id:
                    t["notes"].append({"agent": agent, "text": text[:400], "at": utc_now()})

    def complete(self, task_id, agent, result=None):
        with self._locked() as board:
            for t in board["tasks"]:
                if t["id"] == task_id:
                    t.update(status="done", done_at=utc_now(), result=result)
                    if not t["owner"]:
                        t["owner"] = agent


# ---------------------------------------------------------------- triage (free teammates)

def _dillon_check(case):
    heads = [r for r in case.get("research", []) if r.get("agent") == "Dillon"]
    big = sorted({w for r in heads if r.get("about", "company") == "company"
                  for w in big_news_words(r.get("headline") or r["finding"].split(". ")[0])})
    if big:
        return {"news": True, "headlines": len(heads), "words": big,
                "text": f"{len(heads)} headline(s), real news ({', '.join(big[:4])}): {heads[0]['finding'][:160]}"}
    if heads:
        return {"news": False, "headlines": len(heads), "words": [],
                "text": f"{len(heads)} headline(s), nothing that usually moves a stock: {heads[0]['finding'][:120]}"}
    return {"news": False, "headlines": 0, "words": [], "text": "no single-stock headlines since the last close"}


def _clayton_check(case):
    closes = case.get("price_history_usd") or case.get("prior_closes_usd") or []
    if len(closes) < 21:
        return {"text": "not enough price history to check"}
    last = closes[-1]
    r5 = (last / closes[-6] - 1) * 100
    r20 = (last / closes[-21] - 1) * 100
    daily = [abs(closes[i] / closes[i - 1] - 1) * 100 for i in range(len(closes) - 20, len(closes))]
    sd = sum(daily) / len(daily)
    sma20 = sum(closes[-20:]) / 20
    return {"r5": round(r5, 2), "r20": round(r20, 2), "avg_move": round(sd, 2),
            "vs_sma20": round((last / sma20 - 1) * 100, 2),
            "text": (f"${last:g}: {r5:+.1f}% over 5 days, {r20:+.1f}% over 20, {(last / sma20 - 1) * 100:+.1f}% "
                     f"vs its 20-day average, moves about {sd:.1f}% a day")}


def _setup_check(case):
    s = case.get("setup")
    return {"setup": s["name"], "text": s["why"]} if s else {"setup": None, "text": "no tested setup"}


CHECKS = {"Dillon": _dillon_check, "Clayton": _clayton_check, "Setups": _setup_check}


def triage(board, cases, run="morning", log=print):
    """Free teammates claim and work every candidate in parallel; returns {ticker: findings}."""
    by_ticker = {c["ticker"]: c for c in cases}
    for i, c in enumerate(cases):
        for who in TRIAGERS:
            board.add("triage", c["ticker"], priority=len(cases) - i, run=run, checker=who)
    findings = {t: {} for t in by_ticker}

    def worker(who):
        # Each teammate writes its findings only to its own file (board/<day>-<run>-<agent>.json); the shared
        # task list only gets the claim, a done mark and a one-line summary.
        own = board.path.with_name(f"{board.day}-{run}-{who}.json")
        mine = json.loads(own.read_text()) if own.exists() else {}
        while (task := board.claim(who, kind="triage", checker=who, run=run)) is not None:
            out = CHECKS[who](by_ticker[task["ticker"]])
            findings[task["ticker"]][who] = mine[task["ticker"]] = out
            own.write_text(json.dumps(mine, indent=1))
            board.complete(task["id"], who, {"file": own.name, "summary": out["text"][:160]})
        for t, out in mine.items():  # a re-run of the same day reuses what this teammate already found
            if t in findings:
                findings[t].setdefault(who, out)

    with ThreadPoolExecutor(max_workers=len(TRIAGERS)) as pool:
        list(pool.map(worker, TRIAGERS))
    return findings


def gate(findings):
    """The quality gate: which lane a triaged stock goes to (setup, news, explore) and why."""
    setup = findings.get("Setups", {}).get("setup")
    if setup in (GAP_AND_GO, BREAKOUT, BREAKDOWN):
        return setup, findings["Setups"]["text"]
    if findings.get("Dillon", {}).get("news"):
        return "news", "real news: " + ", ".join(findings["Dillon"]["words"][:4])
    return "explore", "no setup and no real news"


def plan_councils(board, cases, findings, top, explore_slots=EXPLORE_SLOTS, run="morning", log=print):
    """Taylor (lead) turns triage into council tasks: every setup and news stock first, then up to
    explore_slots practice rounds, at most `top` in all. Returns the chosen cases, best first."""
    lanes = []
    for i, c in enumerate(cases):
        lane, why = gate(findings[c["ticker"]])
        lanes.append((PRIORITY[lane], -i, lane, why, c))
    lanes.sort(key=lambda x: (x[0], x[1]), reverse=True)
    chosen, explored = [], 0
    for prio, _, lane, why, c in lanes:
        if len(chosen) >= top:
            break
        if lane == "explore":
            if explored >= explore_slots:
                continue
            explored += 1
        deps = [t["id"] for t in board.tasks() if t["kind"] == "triage" and t["ticker"] == c["ticker"]
                and t.get("run") == run]
        board.add("council", c["ticker"], priority=prio, blocked_by=deps, run=run, lane=lane, why=why)
        c["team"] = {"lane": lane, "why": why, "findings": findings[c["ticker"]]}
        chosen.append(c)
    skipped = [c["ticker"] for *_, c in lanes if c not in chosen]
    return chosen, skipped


def morning_board(root, day, cases, top, emit, chat=None, explore_slots=EXPLORE_SLOTS, log=print):
    """The 7:07 AM round's board: triage the candidates, gate them, and return the cases for the council."""
    board = TeamBoard(root, day, emit, chat)
    if chat:
        chat.post(LEAD, f"Team board for {day}: {len(cases)} candidates from the free scan. Dillon, Clayton and "
                        f"the setup checker, claim them; I'll send only tested setups and real news to the paid "
                        f"council (plus {explore_slots} practice round).", to=list(TRIAGERS), kind="board")
    if cases:
        with board._locked() as b:
            b["as_of"] = cases[0]["as_of"]  # the decision close; the board's stocks trade the session after it
    findings = triage(board, cases, log=log)
    for c in cases:
        f = findings[c["ticker"]]
        if chat and (f.get("Setups", {}).get("setup") or f.get("Dillon", {}).get("news")):
            for who in TRIAGERS:
                if who in f and who != "Clayton":
                    chat.post(who, f"{c['ticker']}: {f[who]['text']}", to=[LEAD], kind="triage")
    chosen, skipped = plan_councils(board, cases, findings, top, explore_slots, log=log)
    lines = [f"{c['ticker']} ({c['team']['lane']}: {c['team']['why'][:80]})" for c in chosen]
    msg = (f"Council today: {'; '.join(lines) if lines else 'nobody, no setup or news worth paying for'}. "
           f"Triaged and skipped for free: {', '.join(skipped[:12]) or 'none'}.")
    log("Team board: " + msg)
    if chat:
        chat.post(LEAD, msg, to=["Patrick", "Matthew", "Cameron"], kind="board")
    emit({"type": "note", "agent": LEAD, "kind": "board", "text": msg[:1400]})
    return board, chosen


# ---------------------------------------------------------------- role briefs: output, recipients, context

ROLES = {
    "Patrick": ("the bull (Claude)", "your case FOR Taylor's trade (stance, points, risks, odds it makes money, "
                "confidence, worth_voting), then debate replies and a yes/no ballot",
                "Taylor (lead) and Matthew read your case; your main point goes to Clayton or Dillon to check; "
                "your ballot counts with Matthew's and Clayton's"),
    "Matthew": ("the bear (Drew's agent)", "your case AGAINST Taylor's trade (stance, points, risks, odds it makes "
                "money, confidence, worth_voting), then debate replies and a yes/no ballot",
                "Taylor (lead) and Patrick read your case; your main worry goes to Dillon or Clayton to check; "
                "your ballot counts with Patrick's and Clayton's"),
}


def stock_history(root, ticker, limit=3):
    """This stock's last few council rounds from the records: what the team decided and how it turned out."""
    rows = []
    for f in list(Path(root).glob("settled/*/*.json")) + list(Path(root).glob("pending/*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        # A pending round carries its whole case; a settled one only the ticker and "<ticker>-<decision close>".
        case = rec.get("case") or {}
        if (rec.get("ticker") or case.get("ticker")) != ticker:
            continue
        as_of = case.get("as_of") or (re.search(r"\d{4}-\d\d-\d\d", rec.get("case_id") or "") or [""])[0]
        votes = rec.get("votes") or {}
        out = rec.get("outcome") or {}
        tally = ", ".join(f"{n} {v.get('vote')}" for n, v in votes.items()) or "no vote"
        result = (f"stock {out['return_pct']:+.2f}% next session" if isinstance(out.get("return_pct"), (int, float))
                  else "not settled yet")
        if isinstance(out.get("trade_return_pct"), (int, float)):
            result += f", the proposed trade {out['trade_return_pct']:+.2f}%"
        rows.append((as_of, f"{as_of or '?'}: {tally}; "
                     f"{'traded' if rec.get('trade') else 'no trade'}; {result}"))
    return [r for _, r in sorted(rows, reverse=True)[:limit]]


def team_brief(case, name, history=None):
    """The block added to a paid agent's prompt: who it is on the team, what it must hand in, who reads it,
    why this stock reached the council, and the team's history on it."""
    role, output, readers = ROLES[name]
    t = case.get("team") or {}
    lines = [f"Team brief. You are {name}, {role}, on Taylor's team (Cameron and Dillon research, Clayton runs "
             f"the numbers, Patrick argues for, Matthew against, Taylor leads and applies the risk rules).",
             f"Your output: {output}.", f"Who reads it: {readers}."]
    if t.get("lane"):
        lines.append(f"Why this stock reached the council today: {t['lane']} ({t.get('why', '')[:200]}).")
    for who, f in (t.get("findings") or {}).items():
        lines.append(f"{who} found: {f.get('text', '')[:200]}")
    if t.get("regime_line"):
        lines.append(t["regime_line"])
    lines.append("If you are unsure or have been losing, say so and ask a teammate or Claude, who runs the team, for help. "
                 "When someone is failing, Claude makes the final call after the vote.")
    lines.append("This stock's recent council history: " + ("; ".join(history) if history else "none, first time."))
    return "\n".join(lines)


# ---------------------------------------------------------------- did the board beat the old way?

def score_boards(root, data, today, emit=lambda event: None, log=print):
    """Free scorecard for each finished board: the next session (open to close) of the stocks the gate sent to
    the council vs the ones it triaged and skipped. Written into the board file once; the Jan 7 review reads it
    to see whether the gate picks better stocks than the old top-3 scan would have."""
    done = []
    for f in sorted(Path(root, "board").glob("????-??-??.json")):
        day = f.stem
        if day >= today:
            continue
        b = json.loads(f.read_text())
        if b.get("scorecard") or not b.get("as_of"):
            continue
        chosen = sorted({t["ticker"] for t in b["tasks"] if t["kind"] == "council" and t.get("run") == "morning"})
        skipped = sorted({t["ticker"] for t in b["tasks"] if t["kind"] == "triage" and t.get("run") == "morning"}
                         - set(chosen))
        if not chosen and not skipped:
            continue
        sess = data.sessions_after(chosen + skipped, b["as_of"])
        ret = {t: round((bars[0][2] / bars[0][1] - 1) * 100, 2) for t, bars in sess.items() if bars and bars[0][1] > 0}
        if not ret:
            continue  # the session has not closed yet
        avg = lambda ts: round(sum(ret[t] for t in ts if t in ret) / max(1, sum(t in ret for t in ts)), 2)  # noqa: E731
        card = {"session": min(bars[0][0] for bars in sess.values() if bars), "chosen_avg_pct": avg(chosen),
                "skipped_avg_pct": avg(skipped), "chosen": {t: ret.get(t) for t in chosen},
                "skipped": {t: ret.get(t) for t in skipped}}
        board = TeamBoard(root, day)
        with board._locked() as bb:
            bb["scorecard"] = card
        text = (f"Board scorecard {day}: stocks sent to the council {card['chosen_avg_pct']:+.2f}% open to close, "
                f"stocks triaged and skipped {card['skipped_avg_pct']:+.2f}%.")
        log(text)
        emit({"type": "note", "agent": LEAD, "kind": "board", "text": text})
        done.append(card)
    return done


# ---------------------------------------------------------------- researchers split the work

def cameron_needed(case):
    """Cameron (paid) claims the research only where Dillon (free) has no headline on the stock."""
    return not any(r.get("agent") == "Dillon" for r in case.get("research", []))


# ---------------------------------------------------------------- direct messages

def _topic_owner(text):
    return "Dillon" if _NEWS_TOPIC.search(text or "") else "Clayton"


def _answer(who, case, question_text):
    if who == "Dillon":
        return _dillon_check(case)["text"].capitalize() + "."
    nums = _clayton_check(case)
    text = nums["text"].capitalize() + "."
    s = case.get("setup")
    if s:
        text += {GAP_AND_GO: " Tested gap-and-go: +1.1% per trade vs the average stock over 10 sessions "
                             "(782 trades, held out +1.1%); about 0% if sold the same day.",
                 BREAKOUT: " Tested breakout: +0.3% vs the average stock over 10 sessions (+0.8% held out).",
                 BREAKDOWN: " Bear-market short: about +0.06% a trade after costs in 10 years of bear days (290 "
                            "trades), so close to break-even; it lost money when held for more than a day."
                 }.get(s["name"], "")
    if case.get("team", {}).get("regime_line"):
        text += " " + case["team"]["regime_line"]
    return text


def ask_teammates(case, arguments, say, bull="Patrick", bear="Matthew"):
    """Patrick sends his main point and Matthew his main worry to the teammate who can check it for free.
    Returns the questions and answers (also posted to the chat, which the ballots read)."""
    qa = []
    for name, field, lead in ((bear, "risks", "My main worry"), (bull, "points", "My main point")):
        a = arguments.get(name) or {}
        items = a.get(field) or a.get("points") or []
        if not items:
            continue
        q = str(items[0])[:300]
        who = _topic_owner(q)
        ans = _answer(who, case, q)
        say(name, f"{who}, can you check this? {lead}: {q}", to=[who], kind="ask")
        say(who, ans, to=[name], kind="answer")
        qa.append({"from": name, "to": who, "question": q, "answer": ans})
    return qa
