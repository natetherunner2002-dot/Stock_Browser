"""Lessons: the agents' shared, versioned memory of what went wrong (and right) in closed rounds.

Built automatically, for free (plain Python, no model calls), every time the daily round settles:

    settled rounds (+ each agent's own post-trade review)  ->  evidence  ->  lessons  ->  prompts / settings

* Patrick, Cameron and OpenAI Matthew read their active lessons in their prompts.
* Clayton learns in numbers, not words: his buy/sell threshold (z_call) is re-tuned walk-forward on his
  own live record, a small step at a time, only when the newer, unseen rounds agree.
* Dillon and Taylor's lessons are shown on the towers and in the report card.

Guards against learning the wrong thing from one bad day:
* A lesson needs at least MIN_CASES cases on at least MIN_DAYS different days before it goes live.
* Evidence fades (half-life HALF_LIFE_DAYS); a lesson whose faded weight drops below RETIRE_WEIGHT is
  retired, and a calibration lesson is retired as soon as the numbers no longer show the problem.
* At most MAX_ACTIVE lessons per agent, phrased as tendencies to weigh, never as hard rules.
* Practice rounds (mock agents or made-up tickers) never count.
* Every change (new, live, retired, setting changed) is written to lessons_log.jsonl with the numbers
  behind it, and lessons.json carries a version number that each round records.
"""
import json
import os
from datetime import date

from .clayton_stats import YEAR, analyze, bench_for, closes_for
from .clayton_stats import Z_CALL as BASE_Z_CALL
from .headlines import research_lean
from .providers import _sentiment

LESSONS_FILE = "lessons.json"
LOG_FILE = "lessons_log.jsonl"

MIN_CASES = 3            # cases behind a lesson before it goes live
MIN_DAYS = 2             # ...spread over at least this many different days
ACTIVATE_WEIGHT = 2.0    # faded evidence weight needed to go live
RETIRE_WEIGHT = 1.0      # below this a live lesson is retired (the gap stops lessons flickering on and off)
HALF_LIFE_DAYS = 14      # evidence weight halves every 14 days
MAX_ACTIVE = 3           # per agent
WINDOW_DAYS = 45         # calibration looks at this many recent days
MAX_TEXT = 260

# Clayton's threshold: walk-forward guard rails.
Z_MIN, Z_MAX, Z_STEP = 0.05, 0.40, 0.05
Z_MIN_ROUNDS = 40        # live real rounds (with a year of history) before any change
Z_MIN_CALLS = 8          # calls under a candidate threshold, in each half, for it to count
Z_COOLDOWN_DAYS = 7      # at most one change a week

INJECT = {"Patrick", "Cameron", "Matthew"}  # agents whose prompts get their lessons
BACKTEST_AGENTS = {"Patrick"}  # agents fed the backtest lessons
PRACTICE_TICKERS = {"ACME", "ELM", "ORIN", "THIN"}
WRONG_CATEGORIES = ("overlooked_information", "already_priced_in", "flawed_assumption")

CATEGORY_TEXT = {
    "overlooked_information": "Recent losing calls overlooked information that was already in the research. "
                              "Before deciding, name the item that cuts most against your side.",
    "already_priced_in": "Recent losing calls leaned on news the price had already moved on. Check how far the "
                         "stock moved since the news before counting it.",
    "flawed_assumption": "In recent losing calls a stated assumption turned out false. Name your riskiest "
                         "assumption and lower your confidence when nothing confirms it.",
}


# ------------------------------------------------------------------ per-round digest (at settle time)

def modes_for(patrick, cameron, matthew="mock"):
    """Which engine each agent used for a round, so practice runs never teach anything."""
    return {"Patrick": patrick, "Cameron": cameron, "Matthew": matthew}


def digest(rec):
    """What the lesson builder needs from a pending round that the settled result doesn't keep."""
    pub = rec.get("pub") or rec.get("case") or {}
    out = {"modes": rec.get("modes") or {}, "lessons_version": rec.get("lessons_version")}
    closes = closes_for(pub) if pub.get("prior_closes_usd") or pub.get("price_history_usd") else None
    if closes:
        a = analyze(closes, bench_for(pub))
        out["clayton_z"] = round(a["z"], 4)
        out["clayton_enough"] = len(closes) > YEAR
    cam = [r for r in pub.get("research", []) if r.get("agent") == "Cameron"]
    if cam:
        items = cam[1:]  # the first item is Cameron's summary
        spec = sum(1 for r in items if not r.get("finding", "").startswith("Fact:"))
        unvetted = sum(1 for r in items if "small or unverified" in (r.get("source") or "")
                       or r.get("finding", "").startswith("Unconfirmed"))
        out["cameron"] = {"items": len(items), "speculation": spec, "unvetted": unvetted}
    prop = rec.get("proposal") or {}
    out["proposal_from"] = "research" if "research leans" in prop.get("why", "") else ("stats" if prop else None)
    research = pub.get("research", [])
    if any("lean" in r for r in research):
        # What the old word list would have said, next to the reading Taylor used, so the change can be judged later.
        out["reading"] = {"lean": sum(research_lean(r) for r in research),
                          "old_word_list": sum(_sentiment(r.get("finding", "")) for r in research)}
    return out


# ------------------------------------------------------------------ evidence from settled rounds

def _real(result):
    return result.get("ticker", "").upper() not in PRACTICE_TICKERS and "learning" in result


def evidence(results):
    """[(agent, key, day, run_id, detail)] from settled results; only rounds the agent really played."""
    ev = []
    for r in results:
        if not _real(r):
            continue
        day, run_id, learn = r["outcome"].get("date") or r.get("day"), r["run_id"], r["learning"]
        modes = learn.get("modes", {})
        for agent in ("Patrick", "Matthew"):
            s, rv = r.get("scores", {}).get(agent), r.get("reviews", {}).get(agent)
            broker = r.get("post_trade_reviews", {}).get(agent)
            if broker and broker["vote_correct"] is not None:
                s, rv = {"vote_correct": broker["vote_correct"]}, broker["review"]
            if not s or not rv or modes.get(agent, "mock") == "mock":
                continue
            if not s.get("vote_correct") and rv.get("category") in WRONG_CATEGORIES \
                    and rv.get("diagnosis_confidence", 1) >= 0.4:
                review_day = ((broker or {}).get("reviewed_on") or day)
                ev.append((agent, f"review:{rv['category']}", review_day, run_id, rv.get("improvement_hypothesis", "")))
        cam = learn.get("cameron")
        if cam and modes.get("Cameron") not in (None, "mock", "off") and learn.get("proposal_from") == "research" \
                and r.get("proposal") and r["outcome"].get("proposed_trade_pnl_usd", 0) < 0 and cam["items"] \
                and (cam["speculation"] + cam["unvetted"]) / (2 * cam["items"]) >= 0.5:
            ev.append(("Cameron", "hype", day, run_id, f"{r['ticker']}: {cam['speculation']} of {cam['items']} "
                                                       f"items speculation, {cam['unvetted']} unvetted"))
    return ev


def _weight(days_ago):
    return 0.5 ** (max(days_ago, 0) / HALF_LIFE_DAYS)


def _days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def calibration(results, today, agent="Patrick"):
    """Patrick's stated odds vs how often the trade actually made money, recent real rounds only."""
    rows = []
    for r in results:
        s = r.get("scores", {}).get(agent)
        a = r.get("arguments", {}).get(agent)
        day = r["outcome"].get("date")
        if not (_real(r) and s and a and day) or r["learning"].get("modes", {}).get(agent, "mock") == "mock":
            continue
        if _days_between(day, today) <= WINDOW_DAYS:
            rows.append((day, r["run_id"], a["probability"], 1.0 if s["trade_profitable"] else 0.0))
    out = {}
    for name, sel in (("over", lambda p: p >= 0.6), ("under", lambda p: p <= 0.4)):
        b = [x for x in rows if sel(x[2])]
        if len(b) >= 2 * MIN_CASES and len({x[0] for x in b}) >= MIN_DAYS:
            said = sum(x[2] for x in b) / len(b)
            got = sum(x[3] for x in b) / len(b)
            out[name] = {"n": len(b), "said": round(said, 3), "got": round(got, 3), "days": len({x[0] for x in b}),
                         "runs": [x[1] for x in b][-20:], "last": max(x[0] for x in b)}
    return out


# ------------------------------------------------------------------ Clayton's threshold

def _clayton_rows(results):
    rows = []
    for r in results:
        learn = r.get("learning", {})
        if not _real(r) or "clayton_z" not in learn or not learn.get("clayton_enough"):
            continue
        actual = r.get("scores", {}).get("Clayton", {}).get("actual_direction")
        if actual is None:
            continue
        rows.append((r["outcome"].get("date"), learn["clayton_z"], actual))
    return sorted(rows)


def _hits(rows, t):
    calls = [(z, a) for _, z, a in rows if abs(z) >= t]
    right = sum(1 for z, a in calls if a == ("up" if z > 0 else "down"))
    return right, len(calls)


def clayton_record(results):
    """Clayton's live record on buy/sell calls (under the threshold each round actually used)."""
    right = n = 0
    for r in results:
        if not _real(r):
            continue
        st, sc = r.get("stats", {}), r.get("scores", {}).get("Clayton", {})
        if st.get("action") in ("buy", "sell") and "direction_correct" in sc:
            n += 1
            right += bool(sc["direction_correct"])
    return right, n


def tune_z_call(results, current, today, last_change=None):
    """Walk-forward: pick the best of (current - step, current, current + step) on the older 2/3 of live
    rounds; keep it only if the newest 1/3, which the choice never saw, agrees. Returns (z, why or None)."""
    rows = _clayton_rows(results)
    if len(rows) < Z_MIN_ROUNDS:
        return current, None
    if last_change and _days_between(last_change, today) < Z_COOLDOWN_DAYS:
        return current, None
    cut = len(rows) * 2 // 3
    old, new = rows[:cut], rows[cut:]
    cands = sorted({round(min(Z_MAX, max(Z_MIN, current + d)), 3) for d in (-Z_STEP, 0, Z_STEP)})

    def rate(rs, t):
        right, n = _hits(rs, t)
        return (right / n, n) if n >= Z_MIN_CALLS else (None, n)

    scored = [(rate(old, t)[0], t) for t in cands]
    scored = [(s, t) for s, t in scored if s is not None]
    if not scored:
        return current, None
    best_s, best = max(scored, key=lambda x: (x[0], -abs(x[1] - current)))
    if best == current:
        return current, None
    new_best, new_n = rate(new, best)
    new_cur, _ = rate(new, current)
    if new_best is None or new_cur is None or new_best <= new_cur:
        return current, None
    old_cur = rate(old, current)[0]
    return best, (f"threshold {current:g} -> {best:g}: older {len(old)} rounds {old_cur:.0%} -> {best_s:.0%}, "
                  f"confirmed on the newest {len(new)} unseen rounds {new_cur:.0%} -> {new_best:.0%} "
                  f"({new_n} calls)")


# ------------------------------------------------------------------ the store

def empty_store():
    return {"version": 0, "updated": None, "lessons": {},
            "settings": {"Clayton": {"z_call": BASE_Z_CALL, "changed": None, "history": []}},
            "record": {}, "rules": {"min_cases": MIN_CASES, "min_days": MIN_DAYS, "half_life_days": HALF_LIFE_DAYS,
                                    "activate_weight": ACTIVATE_WEIGHT, "retire_weight": RETIRE_WEIGHT,
                                    "max_active": MAX_ACTIVE}}


def load(root):
    p = root / LESSONS_FILE
    return json.loads(p.read_text()) if p.exists() else empty_store()


def _clip(text, n=MAX_TEXT):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _week(day):
    y, w, _ = date.fromisoformat(day).isocalendar()
    return f"{y}-W{w:02d}"


def weekly_record(results):
    """Per agent, per ISO week: calls scored and calls right. The report card's trend line reads this."""
    rec = {}
    for r in results:
        day = r["outcome"].get("date")
        if not _real(r) or not day:
            continue
        modes = r["learning"].get("modes", {})
        for agent, s in r.get("scores", {}).items():
            if agent != "Clayton" and modes.get(agent, "mock") == "mock":
                continue
            key = "vote_correct" if "vote_correct" in s and agent != "Clayton" else "direction_correct"
            if key not in s:
                continue
            w = rec.setdefault(agent, {}).setdefault(_week(day), {"n": 0, "right": 0})
            w["n"] += 1
            w["right"] += bool(s[key])
    return rec


def rebuild(results, prev, today):
    """Recompute every lesson from all settled results; prev supplies status history.
    Returns (store, changes); changes is a list of log entries (empty when nothing changed)."""
    store = json.loads(json.dumps(prev)) if prev else empty_store()
    lessons, changes = store.setdefault("lessons", {}), []

    def change(kind, lid, why, **extra):
        changes.append({"at": today, "change": kind, "lesson": lid, "why": why, **extra})

    # 1. Evidence-count lessons (review categories, Cameron hype).
    groups = {}
    for agent, key, day, run_id, detail in evidence(results):
        groups.setdefault((agent, key), []).append((day, run_id, detail))
    seen = set()
    for (agent, key), rows in groups.items():
        rows.sort()
        lid = f"{agent}:{key}"
        seen.add(lid)
        w = round(sum(_weight(_days_between(d, today)) for d, _, _ in rows), 3)
        days = len({d for d, _, _ in rows})
        if key.startswith("review:"):
            cat = key.split(":", 1)[1]
            text = CATEGORY_TEXT[cat]
            last = next((x for _, _, x in reversed(rows) if x), "")
            if last:
                text += f" Your own latest suggestion: \"{_clip(last, 160)}\""
        else:  # Cameron hype
            text = (f"In {len(rows)} recent rounds where most of what you found was speculation or unvetted "
                    "accounts, the side it pointed to lost. Say plainly when the conversation is mostly hype, "
                    "and keep the finding neutral unless a trusted source confirms it.")
        _update(lessons, lid, agent, key, _clip(text), rows, w, days, today, change)

    # 2. Calibration lessons (Patrick): live only while the numbers show the gap.
    cal = calibration(results, today)
    for name in ("over", "under"):
        lid = f"Patrick:calibration:{name}"
        c = cal.get(name)
        gap = c and ((name == "over" and c["said"] - c["got"] >= 0.15) or (name == "under" and c["got"] - c["said"] >= 0.15))
        if gap:
            seen.add(lid)
            text = (f"When you gave {'60% or higher' if name == 'over' else '40% or lower'} odds, the trade made money "
                    f"{c['got']:.0%} of the time ({c['n']} calls, you said {c['said']:.0%} on average). "
                    + ("Keep your odds nearer 50% unless the key facts are confirmed."
                       if name == "over" else "You may be too cautious: give credit when the evidence is solid."))
            rows = [(c["last"], rid, "") for rid in c["runs"]]
            _update(lessons, lid, "Patrick", f"calibration:{name}", _clip(text), rows,
                    weight=float(c["n"]), days=c["days"], today=today, change=change)
        elif lid in lessons and lessons[lid]["status"] == "active":
            l = lessons[lid]
            l.update(status="retired", retired=today, weight=0.0)
            change("retired", lid, "the calibration gap closed (or too few recent calls to show it)")

    # Lessons with no evidence left in the data fade out too.
    for lid, l in lessons.items():
        if lid not in seen and l["status"] == "active" and not lid.startswith("Patrick:calibration"):
            l.update(status="retired", retired=today, weight=0.0)
            change("retired", lid, "no supporting cases left")

    # (At most MAX_ACTIVE per agent are read: active() keeps the best-supported ones.)

    # 3. Clayton's threshold.
    cs = store.setdefault("settings", {}).setdefault("Clayton", {"z_call": BASE_Z_CALL, "changed": None, "history": []})
    z, why = tune_z_call(results, cs["z_call"], today, cs.get("changed"))
    if why:
        cs["history"].append({"at": today, "from": cs["z_call"], "to": z, "why": why})
        cs.update(z_call=z, changed=today)
        change("setting", "Clayton:z_call", why, value=z)
    right, n = clayton_record(results)
    cs["live_record"] = {"right": right, "calls": n}

    store["record"] = weekly_record(results)
    if changes:
        store["version"] = store.get("version", 0) + 1
        for c in changes:
            c["version"] = store["version"]
    store["updated"] = today
    return store, changes


def _update(lessons, lid, agent, key, text, rows, weight, days, today, change):
    l = lessons.get(lid) or {"id": lid, "agent": agent, "key": key, "status": "candidate", "created": today,
                             "activated": None, "retired": None, "times_activated": 0}
    l.update(text=text, cases=len(rows), days=days, weight=weight,
             evidence=[{"day": d, "run_id": r} for d, r, _ in rows[-12:]], last_evidence=rows[-1][0])
    ready = l["cases"] >= MIN_CASES and days >= MIN_DAYS and weight >= ACTIVATE_WEIGHT
    if lid not in lessons and not ready:
        change("new", lid, f"{l['cases']} case(s) on {days} day(s), weight {weight}")
    if l["status"] != "active" and ready:
        l.update(status="active", activated=today, times_activated=l.get("times_activated", 0) + 1)
        change("activated", lid, f"{l['cases']} cases on {days} days, weight {weight} >= {ACTIVATE_WEIGHT}")
    elif l["status"] == "active" and weight < RETIRE_WEIGHT:
        l.update(status="retired", retired=today)
        change("retired", lid, f"evidence faded (weight {weight} < {RETIRE_WEIGHT})")
    lessons[lid] = l


def save(root, store, changes):
    (root / LESSONS_FILE).write_text(json.dumps(store, indent=1, sort_keys=True))
    if changes:
        with open(root / LOG_FILE, "a") as f:
            for c in changes:
                f.write(json.dumps(c, sort_keys=True) + "\n")


def settled_results(root):
    out = []
    for p in sorted(root.glob("settled/*/*.json")):
        try:
            out.append(json.loads(p.read_text()))
        except ValueError:
            continue
    return out


def update(root, today):
    """Rebuild from every settled round in root and save. Returns (store, changes)."""
    store, changes = rebuild(settled_results(root), load(root), today)
    save(root, store, changes)
    return store, changes


# ------------------------------------------------------------------ reading lessons

def active(store, agent):
    ls = [l for l in store.get("lessons", {}).values() if l["agent"] == agent and l["status"] == "active"]
    return sorted(ls, key=lambda l: -l["weight"])[:MAX_ACTIVE]


def prompt_block(store, agent):
    """The few lines an agent reads before its call ('' when it has no live lessons or isn't fed them)."""
    if agent not in INJECT:
        return ""
    ls = active(store, agent)
    if not ls:
        return ""
    lines = "\n".join(f"- {l['text']} ({l['cases']} cases)" for l in ls)
    return (f"Lessons from your own past calls (lessons v{store.get('version', 0)}; each is backed by several "
            f"real rounds, but they are tendencies to weigh, not rules; today's evidence comes first):\n{lines}")


BACKTEST_FILE = os.path.join(os.path.dirname(__file__), "data", "backtest_lessons.json")


def backtest_lessons(path=BACKTEST_FILE):
    """{agent: [text, ...]} from the backtest on years of past prices (examples/backtest.py), or {}."""
    try:
        with open(path) as f:
            return json.load(f).get("agents", {})
    except (OSError, ValueError):
        return {}


def backtest_block(agent, path=BACKTEST_FILE):
    """Lines from the backtest for an agent's prompt ('' when none or the agent isn't fed lessons).
    Separate from prompt_block: these come from replayed history, not the agent's own live calls.
    Only Patrick gets them (Matthew is Drew's agent, fed his own live lessons only)."""
    if agent not in BACKTEST_AGENTS:
        return ""
    ls = backtest_lessons(path).get(agent) or []
    if not ls:
        return ""
    return ("From the backtest on years of past prices (a tendency to weigh, not a rule):\n"
            + "\n".join(f"- {_clip(t, 400)}" for t in ls[:2]))


def backtest_note(path=BACKTEST_FILE):
    """One towers note with what the backtest taught each agent, or None."""
    ls = backtest_lessons(path)
    if not ls:
        return None
    text = " ".join(f"{a}: {t[0]}" for a, t in sorted(ls.items()) if t)
    return {"type": "note", "agent": "Clayton", "kind": "lessons", "text": _clip(f"Backtest lessons. {text}", 1400)}


def towers_notes(store, changes):
    """One note per agent with live lessons or a change today, for the towers."""
    notes = []
    agents = sorted({l["agent"] for l in store.get("lessons", {}).values()} | {"Clayton"})
    changed = {}
    for c in changes:
        changed.setdefault(c["lesson"].split(":", 1)[0], []).append(c)
    for agent in agents:
        ls = active(store, agent)
        parts = []
        if agent == "Clayton":
            cs = store["settings"]["Clayton"]
            rec = cs.get("live_record", {})
            parts.append(f"Call threshold {cs['z_call']:g} volatilities"
                         + (f"; live buy/sell calls right {rec['right']} of {rec['calls']}" if rec.get("calls") else ""))
        parts += [f"{i}) {l['text']}" for i, l in enumerate(ls, 1)]
        for c in changed.get(agent, []):
            parts.append(f"Changed today: {c['change']} {c['lesson'].split(':', 1)[1]} ({c['why']})")
        if not ls and agent != "Clayton" and agent not in changed:
            continue
        tail = "" if agent in INJECT or agent == "Clayton" else " (shown only; not fed to Drew's agent)"
        notes.append({"type": "note", "agent": agent, "kind": "lessons",
                      "text": _clip(f"Learning (v{store.get('version', 0)}){tail}: " + " ".join(parts), 1400)})
    return notes


def summary(store, changes):
    """Short dict for the day file and the scheduled summary."""
    return {"version": store.get("version", 0),
            "active": {a: [l["text"] for l in active(store, a)]
                       for a in sorted({l["agent"] for l in store.get("lessons", {}).values()})},
            "clayton_z_call": store["settings"]["Clayton"]["z_call"],
            "changes": [f"{c['change']} {c['lesson']}: {c['why']}" for c in changes]}


def trend(store, agent, weeks=4):
    """[(week, right, n)] for the last few weeks, oldest first."""
    rec = store.get("record", {}).get(agent, {})
    return [(w, v["right"], v["n"]) for w, v in sorted(rec.items())[-weeks:]]
