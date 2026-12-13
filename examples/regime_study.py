"""Regime study (free, no model calls): how each trade setup did in each kind of market.

Labels every day with predictors.regimes (SPY only, no lookahead), finds every past idea of each setup, and
scores it the way training reps do (enter next open, exit at the setup's hold close, 0.10% costs), also vs
the average stock over the same days. Writes regime_playbook.json, which agents read each round.

    python3 examples/regime_study.py bars.json.gz --out regime_playbook.json --report regime_report.md
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from predictors import regimes as R  # noqa: E402
from predictors import signals as S  # noqa: E402
from predictors.signal_lab import Market  # noqa: E402

COST_PCT = 0.10
LONGS = {  # name: (hold, events)
    "gap_and_go": (10, lambda m: S.gap_go(m, regime=None)),
    "breakout": (10, lambda m: S.breakout(m, regime=None)),
    "dip": (5, lambda m: S.reversal(m, regime=None)),
    "momentum": (10, lambda m: S.momentum(m, top=10, every=5, regime=None)),
}
SHORTS = {}
for _name, _fn, _hold in (("short_gap_down", "gap_down", 2), ("short_breakdown", "breakdown", 3),
                          ("short_fade_runup", "fade_runup", 3), ("short_momentum_losers", "momentum_losers", 1)):
    if hasattr(S, _fn):
        SHORTS[_name] = (_hold, (lambda fn: (lambda m: getattr(S, fn)(m)))(_fn))


def score(m, events, hold, side):
    out = []
    T = len(m.dates)
    for e in events:
        s, t = e.sym, e.t
        if t + hold >= T:
            continue
        entry, exit_ = m.O[s, t + 1], m.C[s, t + hold]
        if not (np.isfinite(entry) and np.isfinite(exit_)) or entry <= 0:
            continue
        with np.errstate(all="ignore"):
            avg = float(np.nanmean(m.C[:, t + hold] / m.O[:, t + 1] - 1)) * 100
        net = side * (exit_ / entry - 1) * 100 - COST_PCT
        out.append((t, net, net - side * avg))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("bars")
    ap.add_argument("--out", default="regime_playbook.json")
    ap.add_argument("--report", default="regime_report.md")
    a = ap.parse_args(argv)
    m = Market.load(a.bars)
    labs = R.label_series(m.spy_C)
    days = defaultdict(int)
    spans = []
    for t, lab in enumerate(labs):
        if lab:
            days[lab] += 1
            if spans and spans[-1][0] == lab:
                spans[-1][2] = m.dates[t]
            else:
                spans.append([lab, m.dates[t], m.dates[t]])
    # SPY's own next-10-day return by regime (what "just own the index" did)
    spy10 = defaultdict(list)
    for t, lab in enumerate(labs):
        if lab and t + 10 < len(m.dates):
            spy10[lab].append((m.spy_C[t + 10] / m.spy_C[t] - 1) * 100)
    by = defaultdict(dict)
    setups = {**{k: (h, f, 1) for k, (h, f) in LONGS.items()}, **{k: (h, f, -1) for k, (h, f) in SHORTS.items()}}
    for name, (hold, fn, side) in setups.items():
        rows = score(m, fn(m), hold, side)
        groups = defaultdict(list)
        for t, net, exc in rows:
            if labs[t]:
                groups[labs[t]].append((net, exc))
        for lab, g in groups.items():
            net = np.array([x[0] for x in g]); exc = np.array([x[1] for x in g])
            by[lab][name] = {"n": len(g), "hold": hold, "avg_pct": round(float(net.mean()), 3),
                             "excess_pct": round(float(exc.mean()), 3), "win_pct": round(float((net > 0).mean() * 100), 1),
                             "t_excess": round(float(exc.mean() / (exc.std(ddof=1) / np.sqrt(len(g)))) if len(g) > 2 else 0.0, 2)}
    lab_today, desc, nums = R.today(m.spy_C)
    play = {"version": 1, "data": f"{m.dates[0]}..{m.dates[-1]}", "days": dict(days),
            "spy_10d_avg_pct": {k: round(float(np.mean(v)), 3) for k, v in spy10.items()},
            "by_regime": by, "today": {"date": m.dates[-1], "label": lab_today, "numbers": nums}}
    Path(a.out).write_text(json.dumps(play, indent=1))
    L = [f"# Regime study ({play['data']})", "", f"Today ({m.dates[-1]}): **{lab_today}** {nums}", "",
         "| regime | days | SPY next 10d |", "|---|---|---|"]
    for lab in R.LABELS:
        if lab in days:
            L.append(f"| {lab} | {days[lab]} | {play['spy_10d_avg_pct'].get(lab, 0):+.2f}% |")
    L += ["", "| regime | setup | trades | avg/trade | vs avg stock | t | wins |", "|---|---|---|---|---|---|---|"]
    for lab in R.LABELS:
        for name, s in sorted(by.get(lab, {}).items(), key=lambda kv: -kv[1]["excess_pct"]):
            L.append(f"| {lab} | {name} | {s['n']} | {s['avg_pct']:+.2f}% | {s['excess_pct']:+.2f}% | {s['t_excess']:+.1f} | {s['win_pct']:.0f}% |")
    L += ["", "Regime spans (first..last day):", ""] + [f"- {a_} {b}..{c}" for a_, b, c in spans if b != c]
    Path(a.report).write_text("\n".join(L) + "\n")
    print("\n".join(L[:60]))


if __name__ == "__main__":
    main()
