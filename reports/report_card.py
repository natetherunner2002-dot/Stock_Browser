"""Weekly agent report card (rubric v2, see reports/RUBRIC.md).

Reads the towers event history (history.json from the towers-history branch,
or any list of tower events) and grades each agent with one common scale.
Free: plain Python, no network, no paid models.

    python3 reports/report_card.py history.json [--days 7] [--end ISO] [--costs costs.json] [--json]

Only rounds on real tickers (real Alpaca prices) are graded. Rounds on the
fictional practice tickers (ACME, ELM, ORIN, THIN) or with mock research are
reported in a separate "practice" column and never count toward a grade.
"""
import argparse
import os
import datetime as dt
import json
import re
import sys
from collections import defaultdict

RUBRIC_VERSION = "v2"
PRACTICE_TICKERS = {"ACME", "ELM", "ORIN", "THIN"}
PREDICTORS = ["Patrick", "Matthew", "Clayton"]
RESEARCHERS = ["Cameron", "Dillon"]
MANAGER = "Taylor"
AGENTS = ["Cameron", "Dillon"] + PREDICTORS + [MANAGER]

# Minimum graded sample for a letter grade; below it the grade is "I" (incomplete).
MIN_SAMPLE = {"predictor": 20, "research": 20, "manager": 10}
MIN_CLOSED_TRADES = 5  # Taylor also needs this many closed trades for a letter

WEIGHTS = {
    "predictor": {"accuracy": 40, "calibration": 20, "pass_discipline": 15, "magnitude": 15, "cost": 10},
    "research": {"lean_accuracy": 35, "sourcing": 30, "uncertainty": 15, "coverage": 10, "cost": 10},
    "manager": {"pnl": 35, "win_rate": 25, "rules": 25, "skip_quality": 15},
}


def clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


# ---- metric -> 0..100 score mappings (fixed; a coin flip lands at 60 = D) ----
def score_rate(rate):  # hit rate / win rate: 50% -> 60, 60% -> 75, 70% -> 90
    return clamp(60 + (rate - 0.5) * 150)


def score_brier(brier):  # 0 -> 100, 0.125 -> 80, 0.25 (coin flip) -> 60
    return clamp(100 - 160 * brier)


def score_gap(gap):  # hit rate when voting minus hit rate when passing: 0 -> 70, +0.2 -> 90
    return clamp(70 + 100 * gap)


def score_miss_ratio(ratio):  # v2: price miss / a no-change guess's miss: 1.0 (no better) -> 60, 0.9 -> 90, 1.1 -> 30
    return clamp(60 + 300 * (1 - ratio))


def actual_move(es):
    """(last close, actual close) from Taylor's 'Results are in: X closed $A (+p% from $B)' chat, else None."""
    for e in es:
        m = re.search(r"closed \$(\d+(?:\.\d+)?) \([+-]?[\d.]+% from \$(\d+(?:\.\d+)?)\)", e.get("text") or "")
        if e.get("kind") == "outcome" and m:
            return float(m.group(2)), float(m.group(1))
    return None


def score_miss_pct(pct):  # v1 (kept for reference): average miss as % of price: 0% -> 100, 1% -> 80, 2% -> 60
    return clamp(100 - 20 * pct)


def score_share(share):  # plain share 0..1 -> 0..100
    return clamp(100 * share)


def score_cost(usd_per_item):  # free 100, <=1c 90, <=5c 75, <=25c 60, more 40
    if usd_per_item <= 0:
        return 100.0
    for cap, s in ((0.01, 90.0), (0.05, 75.0), (0.25, 60.0)):
        if usd_per_item <= cap:
            return s
    return 40.0


def score_return(ret):  # return on money put in: 0% -> 70, +1% -> 80, +3% -> 100, -1% -> 60
    return clamp(70 + 1000 * ret)


def letter(score):
    for cut, g in ((90, "A"), (80, "B"), (70, "C"), (60, "D")):
        if score >= cut:
            return g
    return "F"


# ---- parsing helpers ----
def sym_of(e):
    return e.get("symbol") or (e.get("symbols") or [None])[0]


def round_of(e):
    """Round id: '<SYM>-<stamp>' from ids like 'CRWD-2026-12-03-20261205T023701Z-trade'."""
    for key in ("ref", "id"):
        v = e.get(key) or ""
        m = re.match(r"^(.*?\d{8}T\d{6}Z)", v)
        if m:
            return m.group(1)
    return None


def is_practice(e):
    s = sym_of(e)
    if s in PRACTICE_TICKERS:
        return True
    src = (e.get("source") or "").lower()
    return "mock" in src


REVIEW_RIGHT = re.compile(r"(Right direction|Voted (yes|no), right call)")
REVIEW_WRONG = re.compile(r"(Wrong direction|Voted (yes|no), wrong call)")


def review_vote(text):
    """(vote, right) from 'Voted no, right call' / 'vote no was wrong', else None."""
    first = text.split(". ")[0]
    m = re.search(r"[Vv]oted? (yes|no)(?:, | was )(right|wrong)", first)
    return (m.group(1), m.group(2) == "right") if m else None


def review_right(text, flat_call=False):
    """Right/wrong for grading. A vote verdict wins; a flat (abstain) call with no vote is not graded."""
    v = review_vote(text)
    if v:
        return v[1]
    if flat_call:
        return None
    first = text.split(". ")[0]
    if REVIEW_RIGHT.search(first):
        return True
    if REVIEW_WRONG.search(first):
        return False
    return None


def review_miss_pct(text, target):
    m = re.search(r"off \$(\d+(?:\.\d+)?)", text)
    if not m or not target:
        return None
    return 100.0 * float(m.group(1)) / target


def call_target(call):
    m = re.search(r"to \$(\d+(?:\.\d+)?)", call or "")
    return float(m.group(1)) if m else None


def call_direction(call):
    c = (call or "").lower()
    if re.search(r"\bup\b", c) or "bull case" in c:
        return 1
    if re.search(r"\bdown\b", c):
        return -1
    return 0


def proposed_side(es):
    """+1 buy / -1 sell-short from Taylor's proposal or trade in the round, else None."""
    for e in es:
        t = e.get("text") or ""
        if e.get("kind") == "proposal":
            if t.startswith("Proposal: BUY"):
                return 1
            if t.startswith(("Proposal: SELL", "Proposal: SHORT")):
                return -1
        if e.get("type") == "trade" and e.get("side"):
            return 1 if e["side"].upper() == "BUY" else -1
    return None


def load_events(path):
    with open(path) as f:
        d = json.load(f)
    ev = d.get("events", d) if isinstance(d, dict) else d
    if isinstance(ev, dict):
        ev = [e for v in ev.values() for e in v]
    return ev


# ---- grading ----
def grade(events, start_ms, end_ms, costs, placeholder=()):
    ev = [e for e in events if start_ms <= (e.get("ts") or 0) < end_ms]
    practice_rounds = {round_of(e) for e in ev if is_practice(e) and round_of(e)}
    for e in ev:
        r = round_of(e)
        if r and r.split("-")[0] in PRACTICE_TICKERS:
            practice_rounds.add(r)

    def practice(e):
        r = round_of(e)
        return r in practice_rounds if r else is_practice(e)

    out = {}
    for mode in ("real", "practice"):
        sel = [e for e in ev if practice(e) == (mode == "practice")]
        out[mode] = grade_set(sel, costs if mode == "real" else {})
    for a in placeholder:
        g = out["real"]["agents"].get(a)
        if g and g["grade"] not in ("—",):
            g["grade"] = "I"
            g["notes"].append("Running placeholder (practice) logic this week, not the real model: score shown, no letter.")
    return {"window": [start_ms, end_ms], "events_in_window": len(ev), **out}


def grade_set(ev, costs):
    by_round = defaultdict(list)
    for e in ev:
        r = round_of(e)
        if r:
            by_round[r].append(e)

    # Actual direction per round, inferred from reviews: a vote verdict against the
    # proposed side, or a directional call plus its right/wrong verdict.
    actual = {}
    for r, es in by_round.items():
        preds = {e["agent"]: e for e in es if e.get("type") == "prediction"}
        side = proposed_side(es)
        for e in es:
            if e.get("kind") != "review":
                continue
            v = review_vote(e["text"])
            if v and side:
                yes_ok = v[1] if v[0] == "yes" else not v[1]
                actual.setdefault(r, side if yes_ok else -side)
                continue
            if e["agent"] not in preds or not e["text"].startswith(("Right direction", "Wrong direction")):
                continue
            d = call_direction(preds[e["agent"]].get("call"))
            if d and "bull case" not in (preds[e["agent"]].get("call") or "").lower():
                actual.setdefault(r, d if e["text"].startswith("Right") else -d)
        for e in es:  # closed trades say the move outright
            m = re.search(r"closed \$[\d.]+ \(([+-][\d.]+)%\)", e.get("reason") or "")
            if e.get("type") == "trade" and m:
                actual[r] = 1 if float(m.group(1)) > 0 else -1

    res = {}
    for a in PREDICTORS:
        res[a] = grade_predictor(a, by_round, actual, costs)
    for a in RESEARCHERS:
        res[a] = grade_researcher(a, ev, by_round, actual, costs)
    res[MANAGER] = grade_manager(ev, by_round, actual)
    sides = [(proposed_side(es), actual.get(r)) for r, es in by_round.items()]
    sides = [ok == side for side, ok in sides if side and ok]
    base = {"profited": sum(sides), "proposed": len(sides)} if sides else None
    return {"rounds": len(by_round), "agents": res, "base_rate": base}


def finish(kind, metrics, sample, notes, force_incomplete=None):
    w = WEIGHTS[kind]
    have = {k: v for k, v in metrics.items() if v.get("score") is not None}
    tot = sum(w[k] for k in have)
    score = round(sum(w[k] * have[k]["score"] for k in have) / tot, 1) if tot else None
    if score is None:
        g = "—"
    elif force_incomplete:
        g = "I"
        notes.append(force_incomplete)
    elif sample < MIN_SAMPLE[kind]:
        g = "I"
        notes.append(f"Thin data: {sample} graded item(s), {MIN_SAMPLE[kind]} needed for a letter. Score is provisional.")
    else:
        g = letter(score)
    missing = [k for k in w if k not in have]
    if missing and score is not None:
        notes.append("Not measurable yet: " + ", ".join(missing) + " (weights spread over the rest).")
    return {"kind": kind, "grade": g, "score": score, "sample": sample, "metrics": metrics, "notes": notes}


def grade_predictor(a, by_round, actual_dirs, costs):
    hits, briers, misses, voted_hits, passed_hits = [], [], [], [], []
    calls = 0
    for r, es in by_round.items():
        pred = next((e for e in es if e.get("type") == "prediction" and e["agent"] == a), None)
        rev = next((e for e in es if e.get("kind") == "review" and e["agent"] == a), None)
        passed = any(e.get("kind") == "pass" and e["agent"] == a for e in es)
        if pred:
            calls += 1
        if not rev:
            continue
        call = (pred or {}).get("call") or ""
        ok = review_right(rev["text"], flat_call=bool(pred) and call_direction(call) == 0)
        if ok is None:
            continue
        hits.append(ok)
        (passed_hits if passed else voted_hits).append(ok)
        if pred and pred.get("confidence") is not None:
            low = call.lower()
            if low.startswith(("bull case", "bear case")):
                # council: confidence = chance the proposed trade profits
                side = proposed_side(es)
                if side is None or r not in actual_dirs:
                    continue
                outcome = 1.0 if actual_dirs[r] == side else 0.0
            elif call_direction(call) == 0:
                continue  # flat/abstain calls are not scored for calibration
            else:
                outcome = 1.0 if review_right(rev["text"]) else 0.0
            briers.append((pred["confidence"] - outcome) ** 2)
        target = call_target(pred.get("call")) if pred else None
        mp = review_miss_pct(rev["text"], target)
        move = actual_move(es)
        if mp is not None and move:
            last, close = move
            misses.append((abs(close - target), abs(close - last)))  # (forecast miss, no-change miss) in USD
    m, notes = {}, []
    if hits:
        rate = sum(hits) / len(hits)
        m["accuracy"] = {"value": f"{rate:.0%} right ({sum(hits)}/{len(hits)})", "score": score_rate(rate)}
    if briers:
        b = sum(briers) / len(briers)
        m["calibration"] = {"value": f"Brier {b:.3f}", "score": score_brier(b)}
    if voted_hits and passed_hits:
        gap = sum(voted_hits) / len(voted_hits) - sum(passed_hits) / len(passed_hits)
        m["pass_discipline"] = {"value": f"{gap:+.0%} (voted {len(voted_hits)}, passed {len(passed_hits)})", "score": score_gap(gap)}
    base_miss = sum(b for _, b in misses)
    if misses and base_miss > 0:
        ratio = sum(f for f, _ in misses) / base_miss
        m["magnitude"] = {"value": f"price miss {ratio:.0%} of a no-change guess's ({len(misses)} rounds)",
                          "score": score_miss_ratio(ratio)}
    spend = costs.get(a, 0.0)
    if calls:
        m["cost"] = {"value": f"${spend:.2f} total, ${spend / calls:.4f}/call", "score": score_cost(spend / calls)}
    return finish("predictor", m, len(hits), notes)


def grade_researcher(a, ev, by_round, actual, costs):
    items = [e for e in ev if e.get("type") == "research" and e["agent"] == a]
    m, notes = {}, []
    if items:
        linked = sum(1 for e in items if e.get("links") and "mock" not in (e.get("source") or "").lower())
        m["sourcing"] = {"value": f"{linked}/{len(items)} with a real source link", "score": score_share(linked / len(items))}
        unc = sum(1 for e in items if e.get("uncertainty") or "Uncertainty:" in (e.get("summary") or ""))
        m["uncertainty"] = {"value": f"{unc}/{len(items)} state their uncertainty", "score": score_share(unc / len(items))}
        spend = costs.get(a, 0.0)
        m["cost"] = {"value": f"${spend:.2f} total, ${spend / len(items):.4f}/item", "score": score_cost(spend / len(items))}
    rounds_with = [r for r, es in by_round.items() if any(e.get("type") == "research" and e["agent"] == a for e in es)]
    proposed = [r for r, es in by_round.items() if any(e.get("kind") in ("proposal", "skip") or e.get("type") == "trade" for e in es)]
    if proposed and items:
        m["coverage"] = {"value": f"{len(set(rounds_with) & set(proposed))}/{len(proposed)} rounds", "score": score_share(len(set(rounds_with) & set(proposed)) / len(proposed))}
    lean_hits = []
    for r in rounds_with:
        lean = None
        for e in by_round[r]:
            t = e.get("text") or e.get("reason") or ""
            if "leans positive" in t:
                lean = 1
            elif "leans negative" in t:
                lean = -1
        if lean and r in actual:
            lean_hits.append(lean == actual[r])
    if lean_hits:
        rate = sum(lean_hits) / len(lean_hits)
        m["lean_accuracy"] = {"value": f"research lean right {sum(lean_hits)}/{len(lean_hits)} rounds", "score": score_rate(rate)}
    else:
        notes.append("No rounds where the research lean could be checked against the real move.")
    return finish("research", m, len(items), notes)


def grade_manager(ev, by_round, actual):
    def backtest(e):  # rule replays posted for comparison, not Taylor's own decisions
        return (e.get("id") or "").startswith("replay-") or (e.get("reason") or "").startswith("BACKTEST")
    trades = [e for e in ev if e.get("agent") == MANAGER and e.get("type") == "trade"]
    bt_ids = {e["id"] for e in trades if backtest(e)}
    trades = [e for e in trades if e["id"] not in bt_ids]
    closed = list({e["id"]: e for e in trades if e.get("status") in ("win", "loss")}.values())  # last close per trade
    # One decision can close twice: the simulated round ("<round>-trade") and its Alpaca paper
    # order ("<round>-alpaca-paper"). Count it once, the paper result when the order filled.
    paper_rounds = {e["id"][: -len("-alpaca-paper")] for e in closed if e["id"].endswith("-alpaca-paper")}
    closed = [e for e in closed if not (e["id"].endswith("-trade") and e["id"][: -len("-trade")] in paper_rounds)]
    opened = {e["id"]: e for e in trades if e.get("status") == "open"}
    m, notes = {}, []
    if closed:
        wins = sum(1 for e in closed if e["status"] == "win")
        m["win_rate"] = {"value": f"{wins}/{len(closed)} trades won", "score": score_rate(wins / len(closed))}
        pnl = sum(e.get("pnl") or 0 for e in closed)
        notional = 0.0
        for e in closed:
            q = e.get("qty") or opened.get(e["id"], {}).get("qty") or 0
            mm = re.search(r"closed \$(\d+(?:\.\d+)?) \(([+-]\d+(?:\.\d+)?)%\)", e.get("reason") or "")
            if mm:  # entry price = close / (1 + move)
                notional += q * float(mm.group(1)) / (1 + float(mm.group(2)) / 100)
                continue
            for r_e in by_round.get(round_of(e), []):  # else: price from Taylor's proposal
                pm = re.search(r"at (?:about )?\$(\d+(?:\.\d+)?)", r_e.get("text") or "")
                if r_e.get("kind") == "proposal" and pm:
                    notional += q * float(pm.group(1))
                    break
        ret = pnl / notional if notional else 0.0
        m["pnl"] = {"value": f"${pnl:+.2f} on ${notional:.2f} put in ({ret:+.2%})", "score": score_return(ret)}
    decisions = [r for r, es in by_round.items() if any(e.get("agent") == MANAGER and (e.get("kind") in ("skip", "proposal") or e.get("type") == "trade") for e in es)]
    breaches = 0
    for e in opened.values():
        mm = re.search(r"at \$(\d+(?:\.\d+)?)", e.get("reason") or "")
        if mm and (e.get("qty") or 0) * float(mm.group(1)) > 100.0001:
            breaches += 1
    if decisions:
        m["rules"] = {"value": f"{breaches} risk-rule breach(es) in {len(decisions)} decisions", "score": score_share(1 - breaches / len(decisions))}
    skip_hits = []
    for r in decisions:
        es = by_round[r]
        if not any(e.get("kind") == "skip" for e in es) or r not in actual:
            continue
        side = None
        for e in es:
            t = e.get("text") or ""
            if t.startswith("Proposal: BUY"):
                side = 1
            elif t.startswith(("Proposal: SELL", "Proposal: SHORT")):
                side = -1
        if side:
            skip_hits.append(actual[r] != side)
    if skip_hits:
        m["skip_quality"] = {"value": f"{sum(skip_hits)}/{len(skip_hits)} skipped trades would have lost", "score": score_rate(sum(skip_hits) / len(skip_hits))}
    fi = None
    if len(closed) < MIN_CLOSED_TRADES:
        fi = f"Only {len(closed)} closed trade(s); {MIN_CLOSED_TRADES} needed before Taylor gets a letter."
    return finish("manager", m, len(closed) + len(skip_hits), notes, fi)


# ---- output ----
def fmt_ms(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d")


def to_markdown(rep):
    s, e = rep["window"]
    lines = [f"# Agent report card, {fmt_ms(s)} to {fmt_ms(e - 1)} (rubric {RUBRIC_VERSION})", ""]
    real, prac = rep["real"], rep["practice"]
    lines.append(f"Graded on real-ticker rounds only: {real['rounds']} real round(s), {prac['rounds']} practice round(s) (not graded).")
    lines.append("")
    lines.append("| Agent | Grade | Score | Graded items | Practice score (not graded) |")
    lines.append("|---|---|---|---|---|")
    for a in AGENTS:
        r, p = real["agents"][a], prac["agents"][a]
        sc = "—" if r["score"] is None else f"{r['score']:.0f}"
        ps = "—" if p["score"] is None else f"{p['score']:.0f}"
        lines.append(f"| {a} | {r['grade']} | {sc} | {r['sample']} | {ps} |")
    lines.append("")
    for a in AGENTS:
        r = real["agents"][a]
        lines.append(f"## {a}: {r['grade']}" + ("" if r["score"] is None else f" ({r['score']:.0f})"))
        for k, v in r["metrics"].items():
            lines.append(f"- {k.replace('_', ' ')}: {v['value']} → {v['score']:.0f}")
        for n in r["notes"]:
            lines.append(f"- Note: {n}")
        if not r["metrics"]:
            lines.append("- No real-ticker data this week.")
        lines.append("")
    lines.append("Grades: A 90+, B 80+, C 70+, D 60+ (a coin flip scores about 60), F below. I = incomplete, too little data for a letter.")
    return "\n".join(lines)


def load_costs(path, start_ms, end_ms):
    """{agent: usd}, or the daily-rounds costs.json {"by_day": {"YYYY-MM-DD": {agent: usd}}} summed over the window."""
    with open(path) as f:
        data = json.load(f)
    if "by_day" not in data:
        return data
    lo, hi = fmt_ms(start_ms), fmt_ms(end_ms - 1)
    out = defaultdict(float)
    for day, per in data["by_day"].items():
        if lo <= day <= hi:
            for agent, usd in per.items():
                out[agent] += usd
    return dict(out)


def learning_section(lessons_path, start_ms, end_ms):
    """Markdown 'Learning' section from the daily-rounds lessons.json (+ lessons_log.jsonl beside it).
    Informational only: it does not change any grade."""
    with open(lessons_path) as f:
        store = json.load(f)
    log_path = os.path.join(os.path.dirname(lessons_path) or ".", "lessons_log.jsonl")
    lo, hi = fmt_ms(start_ms), fmt_ms(end_ms - 1)
    changes = []
    if os.path.exists(log_path):
        with open(log_path) as f:
            changes = [c for c in (json.loads(x) for x in f if x.strip()) if lo <= c.get("at", "") <= hi]
    lines = [f"## Learning (lessons v{store.get('version', 0)})",
             "Right calls per week on real rounds (votes for Patrick/Matthew, direction for Clayton), oldest first. "
             "Growth, not perfection: the trend matters more than one week."]
    for agent, weeks in sorted(store.get("record", {}).items()):
        last = sorted(weeks.items())[-4:]
        trend = " → ".join(f"{w[-3:]} {v['right']}/{v['n']} ({v['right'] / v['n']:.0%})" for w, v in last if v["n"])
        lines.append(f"- {agent}: {trend or 'no scored calls yet'}")
    live = [l for l in store.get("lessons", {}).values() if l.get("status") == "active"]
    lines.append("")
    lines.append("Live lessons:" if live else "Live lessons: none yet (a lesson needs 3+ cases on 2+ days).")
    for l in sorted(live, key=lambda l: (l["agent"], -l.get("weight", 0))):
        fed = "" if l["agent"] in ("Patrick", "Cameron") else " (shown only; Drew's agent is not fed lessons)"
        lines.append(f"- {l['agent']}{fed}: {l['text']} ({l.get('cases', '?')} cases)")
    cs = store.get("settings", {}).get("Clayton", {})
    if cs:
        rec = cs.get("live_record") or {}
        lines.append(f"- Clayton's call threshold: {cs.get('z_call')} volatilities"
                     + (f"; live buy/sell calls right {rec['right']} of {rec['calls']}" if rec.get("calls") else ""))
    lines.append("")
    lines.append("Changes this week:" if changes else "Changes this week: none.")
    for c in changes:
        lines.append(f"- {c['at']}: {c['change']} {c['lesson']} ({c['why']})")
    return "\n".join(lines)


# ------------------------------------------------------------------ feedback the agents read

# How to improve each metric, phrased as honest habits, never as ways to game the number.
ADVICE = {
    "accuracy": "{value}: about a coin flip. Vote yes only when the evidence clearly points one way; when it "
                "doesn't, say so and pass instead of guessing.",
    "calibration": "{value}: your stated chances didn't match how often you were right. With no clear edge, keep "
                   "the chance near the base rate{base} and move away from it only for specific, confirmed evidence.",
    "pass_discipline": "{value}: you weren't more right when you voted than when you passed. Save your votes for "
                       "cases that are clearer than usual; pass when the information is thin or unconfirmed.",
    "magnitude": "{value}. Your price targets should beat simply guessing no change; most single-day moves can't "
                 "be seen in past prices, so move a target away from the last close only for a specific reason.",
    "cost": "{value}. Keep answers short and spend effort where the decision is close.",
    "lean_accuracy": "{value}. Keep the overall finding neutral unless a trusted source confirms a direction; "
                     "hype from small accounts has pointed the wrong way.",
    "sourcing": "{value}. Link a real source for every item.",
    "uncertainty": "{value}. On every item, say how sure you are and why (who said it, whether anyone confirmed it).",
    "coverage": "{value}. When you find nothing, say so plainly instead of staying silent.",
    "win_rate": "{value}. Win rate needs more closed trades before it means much; stick to tested setups and the risk rules.",
    "pnl": "{value}. Keep losers small with the stop and let tested setups run their tested holding period.",
    "rules": "{value}. Every decision must stay inside the risk rules.",
    "skip_quality": "{value}. Skip when the votes or the setup are weak; the skipped trades are tracked too.",
}


def feedback(rep, end, max_weak=2):
    """{week_ending, rubric, agents: {name: {grade, score, weakest, advice}}} for predictors/report_feedback.py.

    Weakest = the lowest-scoring metrics under 90 (at most max_weak). Built from the real-round grades only."""
    real = rep["real"]
    base = real.get("base_rate")
    base_txt = (f" (Taylor's proposed trades profited {base['profited']} of {base['proposed']} times this week)"
                if base else "")
    agents = {}
    for name, g in real["agents"].items():
        if g.get("score") is None:
            continue
        ms = sorted(((k, v) for k, v in g["metrics"].items() if v.get("score") is not None and v["score"] < 90),
                    key=lambda kv: kv[1]["score"])[:max_weak]
        agents[name] = {
            "grade": g["grade"], "score": g["score"],
            "weakest": [{"metric": k, "value": v["value"], "score": round(v["score"], 1)} for k, v in ms],
            "advice": [ADVICE[k].format(value=v["value"], base=base_txt) for k, v in ms if k in ADVICE],
        }
    return {"rubric": RUBRIC_VERSION, "week_ending": end.date().isoformat(), "agents": agents}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("history")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--end", help="ISO time the window ends (default now)")
    ap.add_argument("--costs", help="JSON {agent: usd spent in the window}")
    ap.add_argument("--placeholder", default="", help="comma list of agents still on placeholder logic (no letter)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--feedback-out", help="write report_feedback.json (each agent's grade + how to improve) here")
    ap.add_argument("--lessons", help="daily-rounds lessons.json: adds a Learning section (trend, live lessons, changes)")
    a = ap.parse_args(argv)
    end = dt.datetime.fromisoformat(a.end.replace("Z", "+00:00")) if a.end else dt.datetime.now(dt.timezone.utc)
    end_ms = int(end.timestamp() * 1000)
    start_ms = end_ms - a.days * 86400_000
    costs = load_costs(a.costs, start_ms, end_ms) if a.costs else {}
    placeholder = [x.strip() for x in a.placeholder.split(",") if x.strip()]
    rep = grade(load_events(a.history), start_ms, end_ms, costs, placeholder)
    if a.feedback_out:
        with open(a.feedback_out, "w") as f:
            json.dump(feedback(rep, end), f, indent=1)
    if a.json:
        if a.lessons:
            rep["learning"] = learning_section(a.lessons, start_ms, end_ms)
        print(json.dumps(rep, indent=1))
    else:
        print(to_markdown(rep) + ("\n\n" + learning_section(a.lessons, start_ms, end_ms) if a.lessons else ""))


if __name__ == "__main__":
    sys.exit(main())
