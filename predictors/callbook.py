"""The call book: every agent's predictions on many stocks, written down before the outcome and scored later.

No trade is needed to learn who is right. A call is "this stock beats (or trails) the S&P 500 over the next
N sessions", as a probability. It is saved before the entry session opens, entered at that session's open,
closed at the Nth session's close, and scored against SPY over exactly the same window. Because calls are only
ever made about the future, a model that remembers how past days turned out gains nothing.

    record   Book.add(calls)              open.jsonl   (one line per call, never edited)
    settle   Book.settle(bars)            settled.jsonl
    grade    grades(settled)              one row per track ("Patrick:sheet", "Setups:breakout", ...)
    weigh    weights(grades)              what Taylor may do with it (predictors/council.py)

A track's weight stays 1.0 until it has MIN_CALLS graded calls on MIN_DAYS different days. Calls made on the same
day, and overlapping windows, are not independent, so the t-score is built from daily averages with a correction
for the overlap (Newey-West). One good week can't move a weight.
"""
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from .market_data import BENCHMARK, _ny_date, _ny_offset

HORIZON = 5            # sessions
COUNTS_FROM = 0.03     # a probability within 3 points of 50% is "no opinion": recorded, not graded as a call
COST_PCT = 0.10        # round-trip cost charged to every graded call, unless the call names its own (cost_pct)
MIN_CALLS, MIN_DAYS = 100, 20
# t-score of the average daily edge -> weight, checked top to bottom.
# Simulated no-skill callers who lean on one market style pass a bar of 2.0 about 7% of the time, too often with
# this many tracks, so the first bar is 2.5.
STEPS = ((3.25, 1.5), (2.5, 1.25))
CUTS = ((-3.25, 0.0), (-2.5, 0.5))
MAX_WEIGHT = 1.5
MAX_AGE_DAYS = 7       # Taylor ignores a weights file older than this


def read_jsonl(path):
    path = Path(path)
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def entry_rule(now):
    """(day, inclusive): the call enters at the first session on/after `day` (or strictly after it). Calls made
    from 9:25 AM New York on can't have that morning's open."""
    ny = now + _ny_offset(now)
    return ny.strftime("%Y-%m-%d"), (ny.hour, ny.minute) < (9, 25)


def make_call(agent, kind, symbol, p, now, horizon=HORIZON, why="", **extra):
    if not (isinstance(p, (int, float)) and 0 <= p <= 1):
        raise ValueError(f"{agent} {symbol}: probability {p!r} is not between 0 and 1")
    day, inclusive = entry_rule(now)
    return {"id": f"{agent}:{kind}:{symbol}:{_ny_date(now)}", "track": f"{agent}:{kind}", "agent": agent, "kind": kind,
            "symbol": symbol, "p_beat": round(float(p), 4), "horizon": horizon,
            "made_at": now.astimezone(timezone.utc).replace(microsecond=0).isoformat(),
            "entry_day": day, "entry_inclusive": inclusive, "why": why[:300], **extra}


def window(bars, call):
    """The call's sessions from daily bars [(day, open, high, low, close, volume)], or None while still running."""
    ok = [b for b in bars if b[0] > call["entry_day"] or (call["entry_inclusive"] and b[0] == call["entry_day"])]
    return ok[:call["horizon"]] if len(ok) >= call["horizon"] else None


def result(call, bars, spy, bench_bars=None):
    """The scored call, {"void": why} when it can't be scored, or None while it is still running."""
    s = window(spy, call)
    if s is None:
        return None
    b = {x[0]: x for x in bars}
    # A company bought out before the window ends stops trading: its last price is the result, not a missing one.
    first, last = b.get(s[0][0]), next((b[x[0]] for x in reversed(s) if x[0] in b), None)
    if not first or not last or min(first[1], last[4], s[0][1]) <= 0:
        return {**call, "void": f"no price on {s[0][0]}"}
    ret, bench = (last[4] / first[1] - 1) * 100, (s[-1][4] / s[0][1] - 1) * 100
    out = {**call, "entered": s[0][0], "closed": last[0], "return_pct": round(ret, 3), "spy_pct": round(bench, 3),
           "excess_pct": round(ret - bench, 3)}
    if call.get("bench"):   # graded against its own index; the S&P 500 comparison is kept next to it
        own = {x[0]: x for x in bench_bars or []}
        if s[0][0] not in own or s[-1][0] not in own:
            return None
        other = (own[s[-1][0]][4] / own[s[0][0]][1] - 1) * 100
        out.update(bench_pct=round(other, 3), excess_pct=round(ret - other, 3), vs_spy_pct=round(ret - bench, 3))
    return out


class Book:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def open_calls(self):
        return read_jsonl(self.root / "open.jsonl")

    def settled(self):
        return read_jsonl(self.root / "settled.jsonl")

    def add(self, calls):
        """Appends the calls whose id is new (one call per track, stock and day). Returns those added."""
        have = {c["id"] for c in self.open_calls()} | {c["id"] for c in self.settled()}
        new = []
        for c in calls:
            if c["id"] not in have:
                have.add(c["id"])
                new.append(c)
        with (self.root / "open.jsonl").open("a") as f:
            f.writelines(json.dumps(c) + "\n" for c in new)
        return new

    def settle(self, bars):
        still, done = [], []
        for c in self.open_calls():
            r = result(c, bars.get(c["symbol"]) or [], bars.get(BENCHMARK) or [], bars.get(c.get("bench")))
            (still if r is None else done).append(c if r is None else r)
        if done:
            with (self.root / "settled.jsonl").open("a") as f:
                f.writelines(json.dumps(c) + "\n" for c in done)
            (self.root / "open.jsonl").write_text("".join(json.dumps(c) + "\n" for c in still))
        return done


def edge(call, against="excess_pct"):
    """What following the call would have earned over its benchmark after costs, or None when it had no opinion. A call can name
    its side outright (lean 1, -1 or 0: Patrick's best and worst of the sheet); otherwise the probability decides."""
    lean = call.get("lean")
    if lean is None:
        lean = 0 if abs(call["p_beat"] - 0.5) < COUNTS_FROM else 1 if call["p_beat"] > 0.5 else -1
    return None if "void" in call or not lean else lean * call[against] - call.get("cost_pct", COST_PCT)


def t_score(daily, lag):
    """t of the mean of daily averages; `lag` earlier days overlap each one (Newey-West), never below the plain t's
    standard error, with a small-sample correction for how few separate windows there really are."""
    n = len(daily)
    if n < 3:
        return 0.0
    m = sum(daily) / n
    d = [x - m for x in daily]
    plain = sum(x * x for x in d) / n
    var = plain
    for k in range(1, min(lag, n - 1) + 1):
        var += 2 * (1 - k / (lag + 1)) * sum(d[i] * d[i - k] for i in range(k, n)) / n
    blocks = n / (lag + 1)
    se = math.sqrt(max(var, plain) / n) * math.sqrt(blocks / max(blocks - 1, 0.5))
    return m / se if se > 0 else 0.0


def grades(settled):
    tracks = {}
    for c in settled:
        tracks.setdefault(c["track"], []).append(c)
    out = {}
    for track, calls in sorted(tracks.items()):
        rows = [(c, e) for c in calls if (e := edge(c)) is not None]
        by_day = {}
        for c, e in rows:
            by_day.setdefault(c["entered"], []).append(e)
        daily = [sum(v) / len(v) for _, v in sorted(by_day.items())]
        n = len(rows)
        lag = max((c["horizon"] for c, _ in rows), default=1) - 1
        out[track] = {
            "calls": n, "no_opinion": sum("void" not in c for c in calls) - n, "days": len(by_day),
            "horizon": lag + 1,
            "right_pct": round(100 * sum(e + c.get("cost_pct", COST_PCT) > 0 for c, e in rows) / n, 1) if n else None,
            "edge_pct": round(sum(e for _, e in rows) / n, 3) if n else None,
            "t": round(t_score(daily, lag), 2),
            "brier": round(sum((c["p_beat"] - (c["excess_pct"] > 0)) ** 2 for c, _ in rows) / n, 4) if n else None,
            "vs_spy_pct": round(sum(edge(c, "vs_spy_pct") for c, _ in rows) / n, 3)
            if n and all("vs_spy_pct" in c for c, _ in rows) else None,
        }
    return out


def ready(g):
    """Enough to judge: MIN_CALLS calls on MIN_DAYS days, or for holds past 10 sessions, three full holds' worth."""
    return g["calls"] >= MIN_CALLS and g["days"] >= (MIN_DAYS if g["horizon"] <= 10 else 3 * g["horizon"])


def weight(g):
    if not ready(g):
        return 1.0
    for bar, w in STEPS:
        if g["t"] >= bar:
            return w
    for bar, w in CUTS:
        if g["t"] <= bar:
            return w
    return 1.0


def weights(graded, now=None):
    now = now or datetime.now(timezone.utc)
    return {"updated": _ny_date(now), "rule": f"1.0 until {MIN_CALLS}+ graded calls on {MIN_DAYS}+ days",
            "tracks": {t: {**g, "weight": weight(g), "ready": ready(g)}
                       for t, g in graded.items()}}


# ------------------------------------------------------------------ what Taylor reads

VOTER_TRACKS = {"Patrick": ("council", "sheet"), "Matthew": ("council", "sheet"), "Clayton": ("sheet",)}


def load_weights(path, today):
    """{"votes": {agent: weight}, "setups": {setup: weight}} from weights.json, only entries that differ from 1.
    A missing, broken or old file means everyone counts the same, as before."""
    empty = {"votes": {}, "setups": {}}
    try:
        data = json.loads(Path(path).read_text())
        age = (datetime.fromisoformat(today) - datetime.fromisoformat(data["updated"])).days
        if not 0 <= age <= MAX_AGE_DAYS:
            return empty
        ready = {t: min(MAX_WEIGHT, max(0.0, float(v["weight"]))) for t, v in data["tracks"].items() if v.get("ready")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return empty
    votes = {}
    for agent, kinds in VOTER_TRACKS.items():
        w = next((ready[f"{agent}:{k}"] for k in kinds if f"{agent}:{k}" in ready), 1.0)  # votes first, then the sheet
        if w != 1.0:
            votes[agent] = w
    setups = {t.split(":", 1)[1]: w for t, w in ready.items() if t.startswith("Setups:") and w != 1.0}
    return {"votes": votes, "setups": setups}


def live_weights(today):
    """The weights the live rounds use: the file named by CALL_BOOK_WEIGHTS (the workflows fetch it from the signal-book
    branch). CALL_BOOK_WEIGHTS unset or empty = off."""
    path = os.environ.get("CALL_BOOK_WEIGHTS", "").strip()
    return load_weights(path, today) if path else {"votes": {}, "setups": {}}


def report(graded, open_calls, spent=None):
    """Plain-text scoreboard (report.md)."""
    lines = ["# Call book", "",
             "Every call is written down before the open and scored against the S&P 500 later. No trades are placed.", "",
             "| Track | Graded calls | Days | Right | Edge per call after costs | t | Weight |",
             "|---|---|---|---|---|---|---|"]
    waiting = {}
    for c in open_calls:
        waiting[c["track"]] = waiting.get(c["track"], 0) + 1
    for t in sorted(set(graded) | set(waiting)):
        g = graded.get(t)
        if not g or not g["calls"]:
            lines.append(f"| {t} | 0 ({waiting.get(t, 0)} running) | 0 | - | - | - | 1.0 |")
            continue
        lines.append(f"| {t} | {g['calls']} ({waiting.get(t, 0)} running) | {g['days']} | {g['right_pct']:g}% | "
                     f"{g['edge_pct']:+.2f}% | {g['t']:+.2f} | {weight(g):g} |")
    if "Quinn:small" in graded or "Quinn:small" in waiting:
        lines += ["", "Quinn:small covers companies worth $150M-$2B, held 20 sessions and graded against the Russell 2000 "
                      "(IWM) after realistic small-stock trading costs. It needs 60 days before it counts."]
        if (s := graded.get("Quinn:small")) and s.get("vs_spy_pct") is not None:
            lines.append(f"The same calls against the S&P 500 after costs: {s['vs_spy_pct']:+.2f}% each.")
    lines += ["", f"Weights stay at 1.0 until {MIN_CALLS} graded calls on {MIN_DAYS} different days."]
    if spent is not None:
        lines.append(f"Spent on this so far: ${spent:.2f}.")
    return "\n".join(lines) + "\n"
