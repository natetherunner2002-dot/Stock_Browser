"""Study (2026-12-09): the reel's VWAP + EMA9 3-minute day-trade rule, tested on the stocks/ETFs themselves.

96 versions (entry x exit x shorts x skip-first-15-min x trades per day x universe) are scored on the TUNING
years (2022-10 .. 2025-03). The best on tuning, and the version closest to the reel (picked in advance), are
scored once on the HOLDOUT (2025-04 .. now). Real-money bar: beat SPY buy-and-hold after costs, 50+ trades,
max drawdown under 10%, on both periods; per-trade edge clears the luck bar t > sqrt(2 ln 96) on tuning;
beats 90% of random-entry twins.

    python3 examples/vwap_ema_study.py runs/intraday.npz runs/vwap
"""
import itertools
import json
import math
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np  # noqa: E402

from predictors.vwap_ema import ENTRIES, EXITS, indicators, portfolio, run_rule  # noqa: E402

ETFS = ("SPY", "QQQ")
TUNE = (date(2022, 10, 3).toordinal(), date(2025, 3, 31).toordinal())
HOLD = (date(2025, 4, 1).toordinal(), 10**9)
SLIP = {"etf": 0.0002, "stock": 0.0005}  # per side, on top of the next-bar-open fill
LAST_ENTRY = 120  # 15:30
REEL = dict(entry=0, exit=0, shorts=1, skip=0, max_day=3, uni="etfs")  # chosen before looking at results


def load(path):
    z = np.load(path)
    syms, offs, bars = list(z["syms"]), z["offs"], z["bars"]
    out = {}
    for i, s in enumerate(syms):
        b = bars[offs[i]:offs[i + 1]]
        day = b[:, 0].astype(np.int64)
        bar = b[:, 1].astype(np.int64)
        last = np.zeros(len(b), np.int64)
        last[:-1] = day[1:] != day[:-1]
        last[-1] = 1
        o, h, l, c, v = (np.ascontiguousarray(b[:, k]) for k in range(2, 7))
        vwap, ema = indicators(day, o, h, l, c, v)
        out[s] = dict(day=day, bar=bar, last=last, o=o, h=h, l=l, c=c, ema=ema, vwap=vwap)
    return out


def trades_for(m, syms, p, slip_mult=1.0, rnd=None):
    tr = []
    for s in syms:
        d = m[s]
        slip = SLIP["etf" if s in ETFS else "stock"] * slip_mult
        r = rnd[s] if rnd is not None else np.zeros(len(d["c"]), np.int64)
        ei, xi, dr, rt = run_rule(d["day"], d["bar"], d["last"], d["o"], d["h"], d["l"], d["c"], d["ema"],
                                  d["vwap"], 2 if rnd is not None else p["entry"], p["exit"], p["shorts"], p["skip"],
                                  LAST_ENTRY, p["max_day"], slip, r)
        day, bar = d["day"], d["bar"]
        for a, b, r, x in zip(ei, xi, rt, dr):
            tr.append((int(day[a]), int(day[a]) * 1000 + int(bar[a]), int(day[b]) * 1000 + int(bar[b]), float(r),
                       s, int(a), int(b), int(x)))
    return tr


def spy_bh(m, lo, hi, start=10_000.0):
    d = m["SPY"]
    idx = np.where((d["day"] >= lo) & (d["day"] <= hi))[0]
    return start * d["c"][idx[-1]] / d["o"][idx[0]]


def score(m, days, tr, period, slots, pdt=False):
    lo, hi = period
    eq, dd, n, rets, _ = portfolio(tr, days, lo, hi, slots, pdt=pdt)
    r = np.array(rets) if rets else np.zeros(1)
    t = float(r.mean() / (r.std(ddof=1) / math.sqrt(len(r)))) if len(r) > 2 and r.std() > 0 else 0.0
    return dict(final=round(eq, 2), dd=round(dd, 4), trades=n, avg=round(float(r.mean()) * 100, 4),
                win=round(float((r > 0).mean()), 3), t=round(t, 2), spy=round(spy_bh(m, lo, min(hi, days[-1])), 2))


def twins(m, syms, p, tr, period, n=100, seed=7):
    """Random-entry twins: same symbols, exits, costs, direction choice and per-day limits, but entries at random
    bars (about as many as the rule takes). Compared before costs, so twins that exit at once are not
    penalised for slippage. Share of twins whose average trade the rule beats."""
    lo, hi = period
    rng = np.random.default_rng(seed)
    real = [t[3] for t in trades_for(m, syms, p, slip_mult=0.0) if lo <= t[0] <= hi]  # gross, before costs
    per = {s: sum(1 for t in tr if t[4] == s) for s in syms}
    means = []
    for _ in range(n):
        rnd = {}
        for s in syms:
            k = len(m[s]["c"])
            prob = min(1.0, 1.5 * per[s] / max(1, k * 0.9))
            hit = rng.random(k) < prob
            sign = rng.choice(np.array([1, -1], np.int64), k) if p["shorts"] else np.ones(k, np.int64)
            rnd[s] = np.where(hit, sign, 0).astype(np.int64)
        tw = [t[3] for t in trades_for(m, syms, p, slip_mult=0.0, rnd=rnd) if lo <= t[0] <= hi]
        means.append(np.mean(tw) if tw else 0.0)
    rm = float(np.mean(real)) if real else 0.0
    return round(float((rm > np.array(means)).mean()), 3), round(rm * 100, 4), round(float(np.mean(means)) * 100, 4)


def main():
    path, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    m = load(path)
    syms_all = list(m)
    days = sorted(set(int(x) for x in m["SPY"]["day"]))
    unis = {"etfs": [s for s in ETFS if s in m], "all": syms_all}
    slots = {"etfs": 2, "all": 5}
    grid = list(itertools.product(range(2), range(3), (0, 1), (0, 5), (1, 3), ("etfs", "all")))
    bar_t = math.sqrt(2 * math.log(len(grid)))
    rows = []
    for e, x, sh, sk, md, u in grid:
        p = dict(entry=e, exit=x, shorts=sh, skip=sk, max_day=md, uni=u)
        tr = trades_for(m, unis[u], p)
        s = score(m, days, tr, TUNE, slots[u])
        gross = np.mean([t[3] + 2 * SLIP["etf" if t[4] in ETFS else "stock"] for t in tr if TUNE[0] <= t[0] <= TUNE[1]])
        s["gross_avg"] = round(float(gross) * 100, 4)
        s["pass_tune"] = bool(s["final"] > s["spy"] and s["dd"] < 0.10 and s["trades"] >= 50 and s["t"] > bar_t)
        rows.append(dict(p=p, name=name(p), tune=s))
        print(f"{name(p):55s} tune ${s['final']:>9,.0f} vs SPY ${s['spy']:,.0f} DD {s['dd']:.1%} "
              f"n {s['trades']} avg {s['avg']:+.3f}% gross {s['gross_avg']:+.3f}% t {s['t']}", flush=True)
    rows.sort(key=lambda r: (r["tune"]["pass_tune"], r["tune"]["dd"] < 0.10, r["tune"]["final"]), reverse=True)
    best = rows[0]
    reel = next(r for r in rows if r["p"] == REEL)
    picks = [("best on tuning", best)] + ([("closest to the reel", reel)] if reel is not best else [])
    detail = []
    for label, r in picks:
        p, u = r["p"], r["p"]["uni"]
        tr = trades_for(m, unis[u], p)
        h = score(m, days, tr, HOLD, slots[u])
        tw = twins(m, unis[u], p, tr, TUNE)
        twh = twins(m, unis[u], p, tr, HOLD)
        stress = score(m, days, trades_for(m, unis[u], p, slip_mult=2.0), HOLD, slots[u])
        pdt = score(m, days, tr, HOLD, slots[u], pdt=True)
        ok = bool(r["tune"]["pass_tune"] and h["final"] > h["spy"] and h["dd"] < 0.10 and h["trades"] >= 50
              and tw[0] >= 0.9 and twh[0] >= 0.9)
        detail.append(dict(label=label, name=r["name"], p=p, tune=r["tune"], hold=h, twins_tune=tw, twins_hold=twh,
                           hold_double_slip=stress, hold_pdt=pdt, passes=ok))
    passed_tune = sum(r["tune"]["pass_tune"] for r in rows)
    with open(os.path.join(out, "results.json"), "w") as f:
        json.dump(dict(luck_bar_t=round(bar_t, 2), rows=rows, picks=detail, symbols=syms_all), f, indent=1)
    rep = [f"# VWAP + EMA9 3-minute rule ({date.today()})", "",
           f"Symbols: {', '.join(syms_all)}. Tuning {date.fromordinal(TUNE[0])}..{date.fromordinal(TUNE[1])}, "
           f"holdout {date.fromordinal(HOLD[0])}..{date.fromordinal(days[-1])}. $10,000 start each period, "
           f"slippage {SLIP['etf']*1e4:.0f} bps/side ETFs, {SLIP['stock']*1e4:.0f} bps/side stocks, next-bar-open fills.",
           f"{len(rows)} versions, luck bar t > {bar_t:.2f}. Passed tuning: {passed_tune}.", "",
           "| version | tuning $ | SPY $ | DD | trades | avg/trade | gross | t |", "|---|---|---|---|---|---|---|---|"]
    for r in rows[:15]:
        s = r["tune"]
        rep.append(f"| {r['name']} | {s['final']:,.0f} | {s['spy']:,.0f} | {s['dd']:.1%} | {s['trades']} | "
                   f"{s['avg']:+.3f}% | {s['gross_avg']:+.3f}% | {s['t']} |")
    rep += ["", "## Holdout (scored once)", ""]
    for d in detail:
        h = d["hold"]
        rep.append(f"- **{d['label']}**: {d['name']}. Holdout ${h['final']:,.0f} vs SPY ${h['spy']:,.0f}, DD {h['dd']:.1%}, "
                   f"{h['trades']} trades, avg {h['avg']:+.3f}%, win {h['win']:.0%}, t {h['t']}. "
                   f"Twins beaten: tuning {d['twins_tune'][0]:.0%}, holdout {d['twins_hold'][0]:.0%}. "
                   f"Double slippage: ${d['hold_double_slip']['final']:,.0f}. With PDT limit (3 per 5 days): "
                   f"${d['hold_pdt']['final']:,.0f} ({d['hold_pdt']['trades']} trades). PASSES: {d['passes']}")
    open(os.path.join(out, "report.md"), "w").write("\n".join(rep) + "\n")
    print("\n".join(rep))


def name(p):
    return (f"{ENTRIES[p['entry']]}/exit {EXITS[p['exit']]}/{'long+short' if p['shorts'] else 'long'}/"
            f"{'skip15' if p['skip'] else 'open'}/{p['max_day']}pd/{p['uni']}")


if __name__ == "__main__":
    main()
