"""Study (2026-12-12): post-earnings drift. Do stocks that beat earnings by a wide margin, or jump on their
earnings day, keep beating SPY for weeks afterwards? Next signal test after insider buying failed.

Data: examples/fetch_earnings.py (Nasdaq earnings calendar: report date, before open / after close,
EPS actual vs consensus, surprise %).
Leak rules:
  * Reaction day = the report day for "before the open" reports, otherwise the NEXT session (after-close and
    "time not given" are both treated as after the close, which can only make us later, never earlier).
  * Normal versions decide at the reaction day's close (so they may use the day-1 move) and buy the next open.
  * "fast" versions use the surprise only (public before the reaction day's open) and buy the reaction day's open.
Periods: the signal lab's tuning years (2022-10..2025-04) and holdout (2025-04..2026-12). A version only counts
if it passes BOTH (beat SPY after costs, 50+ trades, drawdown under 10%, beat 90%+ of random twins).
All versions below were written down before any result was seen.

    python3 examples/earnings_drift_study.py runs/bars.json.gz runs/earnings.json.gz runs/earnings
"""
import gzip
import json
import math
import os
import sys
import time
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.signal_lab import Event, Market, Rules, luck_check, periods, reaction_index, simulate  # noqa: E402
from predictors.morning_scan import forward_stats  # noqa: E402


def load(path, m):
    with gzip.open(path, "rt") as fh:
        d = json.load(fh)
    out, seen = [], set()
    for r in d["rows"]:
        if r["sym"] not in m.si:
            continue
        s = r.get("surprise")
        if s is None and r.get("eps") is not None and r.get("forecast"):
            s = (r["eps"] - r["forecast"]) / abs(r["forecast"]) * 100
        before_open = "pre" in (r.get("time") or "")
        t = reaction_index(m.dates, r["date"], after_close=not before_open)
        if t is None or t < 1:
            continue
        key = (r["sym"], t)
        if key in seen:
            continue
        seen.add(key)
        i = m.si[r["sym"]]
        with np.errstate(all="ignore"):
            gap = m.O[i, t] / m.C[i, t - 1] - 1
            day1 = m.C[i, t] / m.C[i, t - 1] - 1
            oc = m.C[i, t] / m.O[i, t] - 1
        out.append({**r, "s": i, "t": t, "surp": s, "gap": gap, "day1": day1, "oc": oc})
    # previous quarter's surprise for the same stock
    by = defaultdict(list)
    for r in out:
        by[r["s"]].append(r)
    for rs in by.values():
        rs.sort(key=lambda r: r["t"])
        prev = None
        for r in rs:
            r["prev_surp"] = prev
            prev = r["surp"]
    return d, out


def ok(x):
    return x is not None and np.isfinite(x)


def events(rows, keep, score, fast=False):
    out = []
    for r in rows:
        if not keep(r):
            continue
        t = r["t"] - 1 if fast else r["t"]
        out.append(Event(t, r["s"], +1, float(score(r)), {"setup": "earnings_drift", "surp": r["surp"]}))
    return out


def main():
    bars, path, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    meta, rows = load(path, m)
    with np.errstate(all="ignore"):
        jump = np.nanmax(np.abs(m.C[:, 1:] / m.C[:, :-1] - 1), axis=1)
    bad = {i for i in np.nonzero(jump > 0.6)[0]}
    rows = [r for r in rows if r["s"] not in bad]
    ds, de, hs, he = periods(m)
    log, res = [], []

    def say(s=""):
        print(s, flush=True)
        log.append(s)

    has_s = [r for r in rows if ok(r["surp"])]
    say("# Post-earnings drift: do big earnings winners keep beating SPY?")
    say(f"Source: {meta['source']} ({meta['start']}..{meta['end']}, {meta.get('failed_days', 0)} days failed). "
        f"{len(rows)} earnings reports in our list ({len({r['s'] for r in rows})} stocks), {len(has_s)} with a surprise %. "
        f"Beats: {sum(r['surp'] > 0 for r in has_s)}, beats by 10%+: {sum(r['surp'] >= 10 for r in has_s)}.")
    say(f"Tuning {m.dates[ds]}..{m.dates[de]}, holdout {m.dates[hs]}..{m.dates[he]}. "
        f"Dropped for broken price history: {', '.join(sorted(m.syms[i] for i in bad)) or 'none'}.")
    say("Rule to pass: tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.")

    S = lambda r: r["surp"] if ok(r["surp"]) else -1e9  # noqa: E731
    surp = lambda lo: (lambda r: ok(r["surp"]) and r["surp"] >= lo)  # noqa: E731
    variants = [
        ("all beats (surprise > 0)", dict(keep=lambda r: ok(r["surp"]) and r["surp"] > 0, score=S)),
        ("beat by 10%+", dict(keep=surp(10), score=S)),
        ("beat by 25%+", dict(keep=surp(25), score=S)),
        ("beat 10%+ and day-1 up 3%+", dict(keep=lambda r: surp(10)(r) and ok(r["day1"]) and r["day1"] >= 0.03, score=S)),
        ("beat 10%+ but day-1 down", dict(keep=lambda r: surp(10)(r) and ok(r["day1"]) and r["day1"] < 0, score=S)),
        ("beat 10%+ two quarters in a row", dict(keep=lambda r: surp(10)(r) and ok(r["prev_surp"]) and r["prev_surp"] >= 10, score=S)),
        ("earnings gap up 3%+", dict(keep=lambda r: ok(r["gap"]) and r["gap"] >= 0.03, score=lambda r: r["gap"])),
        ("earnings gap up 5%+, closed above open", dict(keep=lambda r: ok(r["gap"]) and r["gap"] >= 0.05 and r["oc"] >= 0,
                                                        score=lambda r: r["gap"])),
        ("earnings day up 5%+", dict(keep=lambda r: ok(r["day1"]) and r["day1"] >= 0.05, score=lambda r: r["day1"])),
        ("fast: beat 10%+, buy reaction-day open", dict(keep=surp(10), score=S, fast=True)),
        ("fast: beat 25%+, buy reaction-day open", dict(keep=surp(25), score=S, fast=True)),
    ]
    holds = {"2 weeks": 10, "1 month": 21, "3 months": 63}
    n = 0
    for name, kw in variants:
        ev = events(rows, **kw)
        nd = sum(ds <= e.t <= de for e in ev)
        nh = sum(hs <= e.t <= he for e in ev)
        say(f"\n## {name} ({nd} tuning / {nh} holdout signals)")
        for hname, h in holds.items():
            n += 1
            rules = Rules(slots=20, hold=h)
            row = {"variant": name, "hold": hname}
            ok_all = True
            for pname, (a, b) in (("tuning", (ds, de)), ("holdout", (hs, he))):
                fs = forward_stats(m, ev, h, a - 1, b)
                r = simulate(m, ev, rules, a, b, name=f"{name} {hname}")
                luck = luck_check(m, ev, rules, a, b, seeds=20)
                good = r.passed and luck["beat_share"] >= 0.9
                ok_all &= good
                if fs is None:
                    say(f"{hname:<9} {pname:<8} too few signals")
                    ok_all = False
                    continue
                say(f"{hname:<9} {pname:<8} ${r.final_equity:,.0f} vs SPY ${r.spy_equity:,.0f}, DD {r.max_dd_pct:.1f}%, "
                    f"{r.trades} trades, twins {luck['beat_share'] * 100:.0f}% | per pick vs avg stock "
                    f"{fs['vs_avg_pct']:+.2f}% (t {fs['vs_avg_t']:+.1f}), vs SPY {fs['vs_spy_pct']:+.2f}% "
                    f"-> {'pass' if good else 'fail'}{': ' + '; '.join(r.why) if r.why else ''}")
                row[pname] = {**fs, "final": r.final_equity, "spy": r.spy_equity, "dd": r.max_dd_pct,
                              "trades": r.trades, "twins": luck["beat_share"], "passed": good}
            row["PASS"] = ok_all
            if ok_all:
                say(f"{'':<9} ==> PASSES BOTH")
            res.append(row)
    passed = [f"{r['variant']} / {r['hold']}" for r in res if r["PASS"]]
    tun = [f"{r['variant']} / {r['hold']}" for r in res if r.get("tuning", {}).get("passed")]
    say(f"\n{n} checks; luck bar for t: {math.sqrt(2 * math.log(n)):.2f}")
    say(f"Passed tuning: {', '.join(tun) or 'none'}")
    say(f"Passed tuning AND holdout: {', '.join(passed) or 'none'}")
    with open(os.path.join(out, "results.json"), "w") as fh:
        json.dump(res, fh, indent=1, default=float)
    with open(os.path.join(out, "report.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f}s")
