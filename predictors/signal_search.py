"""Self-search: the agents keep looking for new trading patterns so they never go stale.

Every run (weekly, free, no model calls):
  1. propose   new candidate rules: random combinations of 1-3 conditions on the feature menu below, plus
               mutations of the best candidates so far, plus hypotheses from the agents' own closed trades
               (conditions that separated their winners from their losers, see from_own_trades)
  2. dev       score each candidate on the DEV years only (portfolio replay, costs, SPY, drawdown)
  3. holdout   a candidate that passes DEV with a strong enough t-stat is scored ONCE on the holdout and
               against random twins (same days, random stocks); the t-stat it needs grows with the number of
               candidates ever tried, so trying thousands of rules cannot manufacture a lucky winner
  4. forward   holdout winners become "forward" candidates: from the day they were found they are tracked
               on new days only (data nobody could have tuned on). After 50+ forward trades that still beat
               SPY and their random twins with drawdown under 10%, they become "ready": shown to the agents as
               a setup they can vote on. Nothing goes to real money without Nate's OK.
  5. retire    a forward/ready rule whose forward results fall behind SPY or its twins is retired.

Everything tried is kept in the registry (signal_registry.json) so the count of attempts is honest.
"""
from __future__ import annotations

import hashlib
import json
import math
import random

import numpy as np

from .signal_lab import BAR, Event, Rules, luck_check, periods, simulate
from .signals import _features

# feature name -> (description, thresholds to try, direction(s))
MENU = {
    "gap": ("opening gap vs yesterday's close", [-0.06, -0.04, -0.02, 0.02, 0.04, 0.06]),
    "vratio": ("volume vs 20-day average", [1.5, 2.0, 3.0, 5.0]),
    "abn1": ("today's move vs the market, in volatilities", [-3.0, -2.0, -1.0, 1.0, 2.0, 3.0]),
    "r5": ("5-day return", [-0.10, -0.05, 0.05, 0.10]),
    "r21": ("21-day return", [-0.15, -0.08, 0.08, 0.15]),
    "mom12_1": ("12-month return skipping the last month", [-0.2, 0.0, 0.3, 0.6]),
    "rng_pos": ("where the close sits in the day's range (0 low, 1 high)", [0.2, 0.5, 0.8]),
    "hi_dist": ("close vs 52-week high", [-0.30, -0.15, -0.05, -0.01]),
    "trend50": ("close vs 50-day average", [-0.10, -0.03, 0.03, 0.10]),
    "spy_trend": ("SPY vs its 200-day average", [-0.03, 0.0, 0.03]),
}
HOLDS = (5, 10, 20)
SLOTS = 20


def feature_matrix(m, name):
    f = _features(m)
    if name in f:
        return f[name]
    if name == "hi_dist":
        f[name] = m.C / f["hi252"] - 1
    elif name == "trend50":
        f[name] = m.C / f["sma50"] - 1
    elif name == "spy_trend":
        f[name] = np.broadcast_to((m.spy_C / f["spy_sma200"] - 1)[None, :], m.C.shape)
    return f[name]


def rule_id(rule):
    return hashlib.sha1(json.dumps(rule, sort_keys=True).encode()).hexdigest()[:10]


def describe(rule):
    parts = [f"{MENU[c['f']][0]} {c['op']} {c['x']:g}" for c in rule["when"]]
    side = "buy" if rule["side"] > 0 else "short"
    return f"{side} when " + " and ".join(parts) + f"; hold {rule['hold']} days"


def events_for(m, rule, start=260):
    f = _features(m)
    mask = np.isfinite(m.C) & (np.nan_to_num(f["advol20"]) >= 20e6)
    for c in rule["when"]:
        x = feature_matrix(m, c["f"])
        mask &= (x >= c["x"]) if c["op"] == ">=" else (x <= c["x"])
    mask[:, :start] = False
    score = np.abs(np.nan_to_num(f["abn1"]))
    out = []
    for s, t in zip(*np.nonzero(mask)):
        out.append(Event(int(t), int(s), rule["side"], float(score[s, t]), {"setup": rule_id(rule)}))
    return out


def random_rule(rng):
    k = rng.choice([1, 2, 2, 3])
    feats = rng.sample(list(MENU), k)
    when = []
    for name in feats:
        x = rng.choice(MENU[name][1])
        op = ">=" if x > 0 or name in ("vratio", "rng_pos") and x >= 0.5 else "<="
        if name in ("vratio",):
            op = ">="
        when.append({"f": name, "op": op, "x": x})
    return {"side": rng.choice([1, 1, 1, -1]), "hold": rng.choice(HOLDS), "when": sorted(when, key=lambda c: c["f"])}


def mutate(rule, rng):
    r = json.loads(json.dumps(rule))
    move = rng.choice(["threshold", "hold", "drop", "add"])
    if move == "threshold" and r["when"]:
        c = rng.choice(r["when"])
        c["x"] = rng.choice(MENU[c["f"]][1])
    elif move == "hold":
        r["hold"] = rng.choice(HOLDS)
    elif move == "drop" and len(r["when"]) > 1:
        r["when"].pop(rng.randrange(len(r["when"])))
    else:
        extra = random_rule(rng)["when"][0]
        if extra["f"] not in {c["f"] for c in r["when"]}:
            r["when"].append(extra)
    r["when"] = sorted(r["when"], key=lambda c: c["f"])
    return r


def needed_t(n_tried):
    """Excess t-stat (vs the average stock) a DEV result needs before it is scored on the holdout. Grows like sqrt(2 ln N): the best of N
    random rules with no edge would reach about that by luck alone."""
    return max(2.5, math.sqrt(2 * math.log(max(n_tried, 2))))


def from_own_trades(trades, rng, limit=5):
    """Hypotheses from the agents' own closed trades: for each feature, if the winners and losers differ
    clearly at entry, propose a rule that keeps the winners' side of that feature. trades: dicts with the
    entry features ("features": {name: value}) and "net_pct". Returns rules (they still have to pass)."""
    rows = [t for t in trades if isinstance(t.get("features"), dict)]
    if len(rows) < 12:
        return []
    out = []
    for name, (_, grid, *_) in MENU.items():
        w = [t["features"].get(name) for t in rows if t["net_pct"] > 0]
        l = [t["features"].get(name) for t in rows if t["net_pct"] <= 0]
        w = [x for x in w if x is not None]
        l = [x for x in l if x is not None]
        if len(w) < 5 or len(l) < 5:
            continue
        mw, ml = float(np.median(w)), float(np.median(l))
        spread = float(np.std(w + l)) or 1.0
        if abs(mw - ml) / spread < 0.5:
            continue
        x = min(grid, key=lambda g: abs(g - (mw + ml) / 2))
        out.append({"side": 1, "hold": 10, "when": [{"f": name, "op": ">=" if mw > ml else "<=", "x": x}],
                    "origin": "own_trades"})
    rng.shuffle(out)
    return out[:limit]


def search(m, registry, n_new=60, seed=None, own_trades=None, today=None, log=print):
    """One search round. registry: {"tried": int, "rules": {id: {...}}}. Returns the updated registry."""
    rng = random.Random(seed)
    rules = registry.setdefault("rules", {})
    ds, de, hs, he = periods(m)
    best = sorted((r for r in rules.values() if r.get("dev")), key=lambda r: -r["dev"]["excess_t"])[:5]
    cands = [mutate(b["rule"], rng) for b in best for _ in range(2)]
    cands += from_own_trades(own_trades or [], rng)
    while len(cands) < n_new:
        cands.append(random_rule(rng))
    new = 0
    for rule in cands:
        origin = rule.pop("origin", "search")
        rid = rule_id(rule)
        if rid in rules:
            continue
        registry["tried"] = registry.get("tried", 0) + 1
        new += 1
        ev = events_for(m, rule)
        rr = Rules(slots=SLOTS, hold=rule["hold"])
        dev = simulate(m, ev, rr, ds, de, name=rid)
        entry = {"rule": rule, "text": describe(rule), "origin": origin, "found": today, "status": "tried",
                 "dev": {k: getattr(dev, k) for k in ("trades", "avg_net_pct", "t_stat", "excess_pct_avg",
                                                      "excess_t", "final_equity", "spy_equity", "max_dd_pct",
                                                      "passed")}}
        rules[rid] = entry
        if dev.passed and dev.excess_t >= needed_t(registry["tried"]):
            hold = simulate(m, ev, rr, hs, he, name=rid)
            luck = luck_check(m, ev, rr, hs, he, seeds=10)
            entry["holdout"] = {k: getattr(hold, k) for k in ("trades", "avg_net_pct", "t_stat", "excess_pct_avg",
                                                              "excess_t", "final_equity", "spy_equity",
                                                              "max_dd_pct", "passed", "why")}
            entry["holdout"]["twin_beat_share"] = luck["beat_share"]
            ok = hold.passed and hold.excess_t >= 2.0 and luck["beat_share"] >= 0.9
            entry["status"] = "forward" if ok else "holdout_failed"
            entry["forward_from"] = m.dates[-1] if ok else None
            log(f"  {rid} {entry['status']}: {entry['text']} | dev excess t {dev.excess_t:+.1f}, holdout {hold.line()}")
    log(f"search: {new} new rules tried ({registry['tried']} ever), needed dev t {needed_t(registry['tried']):.1f}")
    return registry


def forward_check(m, registry, log=print):
    """Score forward/ready rules on the days after they were found (data nobody tuned on)."""
    for rid, e in registry.get("rules", {}).items():
        if e.get("status") not in ("forward", "ready") or not e.get("forward_from"):
            continue
        if e["forward_from"] not in m.ix:
            continue
        s = m.ix[e["forward_from"]] + 1
        if s >= len(m.dates) - 1:
            continue
        ev = events_for(m, e["rule"], start=s - 1)
        rr = Rules(slots=SLOTS, hold=e["rule"]["hold"])
        res = simulate(m, ev, rr, s, len(m.dates) - 1, name=rid)
        luck = luck_check(m, ev, rr, s, len(m.dates) - 1, seeds=10) if res.trades else {"beat_share": 0}
        e["forward"] = {"trades": res.trades, "avg_net_pct": res.avg_net_pct, "final_equity": res.final_equity,
                        "spy_equity": res.spy_equity, "max_dd_pct": res.max_dd_pct,
                        "twin_beat_share": luck["beat_share"], "through": m.dates[-1]}
        if res.trades >= BAR["min_trades"]:
            good = res.passed and luck["beat_share"] >= 0.9
            e["status"] = "ready" if good else "retired"
        elif res.trades >= 20 and res.final_equity < res.spy_equity * 0.95:
            e["status"] = "retired"
        log(f"  forward {rid} [{e['status']}] {res.trades} trades, ${res.final_equity:,.0f} vs SPY ${res.spy_equity:,.0f}")
    return registry


# Rules a person or an earlier study asked to watch on new days, whatever the search finds. Each is
# tracked from the date given (forward only), so it gets the same clean test as a search find.
WATCH = [
    ({"side": 1, "hold": 10, "when": [{"f": "gap", "op": ">=", "x": 0.04}, {"f": "mom12_1", "op": ">=", "x": 0.0},
                                      {"f": "vratio", "op": ">=", "x": 3.0}]},
     "combo study 2026-12-08: gap-and-go + 12-month momentum above 0", "2026-12-07"),
    ({"side": 1, "hold": 10, "when": [{"f": "gap", "op": ">=", "x": 0.04}, {"f": "vratio", "op": ">=", "x": 3.0}]},
     "signal lab 2026-12-08: gap-and-go", "2026-12-07"),
]


def add_watch(registry, watch=WATCH):
    """Put the watched rules in the registry as forward candidates (once each; never counted as tries)."""
    rules = registry.setdefault("rules", {})
    for rule, why, since in watch:
        rule = {**rule, "when": sorted(rule["when"], key=lambda c: c["f"])}
        rid = rule_id(rule)
        if rid not in rules:
            rules[rid] = {"rule": rule, "text": describe(rule), "origin": why, "found": since, "status": "forward",
                          "forward_from": since, "dev": {"excess_t": 0.0}}
    return registry
