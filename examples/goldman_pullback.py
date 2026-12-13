"""Follow-up (2026-12-13): value and momentum with a "pull back when it starts losing" rule.

The Goldman study (examples/goldman_study.py) found momentum and value beat SPY in both periods but fell 10-43%
at their worst. Every version below adds one drawdown control, all written down before any were scored:

  stop 10%            sell a stock that falls 10% from what we paid
  trailing 10%        sell a stock once it is 10% below its best close since we bought it
  losing-streak brake skip the month's buys when the strategy's own shadow basket lost money over the
                      last 3 months (the shadow keeps being tracked while paused, so it can switch back on)
  drawdown brake 5%   skip the month's buys when the shadow basket is 5%+ below its 6-month high
  calm market         only buy when SPY's 1-month volatility is below its 1-year median
  SPY 50-day trend    only buy while SPY is above its 50-day average
  half size + SPY     20 stocks at half size (40 slots), idle money in SPY while SPY is above its 200-day
  brake + half size   losing-streak brake and half size + SPY together

Same bar and periods as the signal lab. The shadow basket only uses months that have already ended.

    python3 examples/goldman_pullback.py runs/bars.json.gz runs/goldman_data.json.gz runs/pullback
"""
import gzip
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.signal_lab import Market, Rules, luck_check, periods, rolling_mean, rolling_std, simulate  # noqa: E402
from predictors.morning_scan import forward_stats  # noqa: E402
from examples.goldman_study import MONTH, TOP, factor_events  # noqa: E402


def shadow_ok(m, ev, rule, slip=5e-4):
    """Months (decision days) the brake allows. The shadow basket bought at t+1's open and sold at t+MONTH's close
    is known only from day t+MONTH on, i.e. at the next decision."""
    by_t = {}
    for e in ev:
        by_t.setdefault(e.t, []).append(e)
    ts = sorted(by_t)
    rets = []
    for t in ts:
        a, b = t + 1, min(t + MONTH, len(m.dates) - 1)
        with np.errstate(all="ignore"):
            r = np.array([m.C[e.sym, b] / m.O[e.sym, a] * (1 - slip) ** 2 - 1 for e in by_t[t]])
        r = r[np.isfinite(r)]
        rets.append(float(r.mean()) if len(r) else 0.0)
    allow, curve = set(), [1.0]
    for k, t in enumerate(ts):
        hist = curve  # curve[j] = value after month j-1 ended; months before k have ended by t
        if rule == "streak":
            ok = len(hist) < 4 or hist[-1] / hist[-4] >= 1.0
        else:  # "dd5"
            peak = max(hist[-7:])
            ok = hist[-1] / peak >= 0.95
        if ok:
            allow.add(t)
        curve.append(curve[-1] * (1 + rets[k]))
    return allow


def main():
    bars, gpath, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    with gzip.open(gpath, "rt") as fh:
        g = json.load(fh)
    ds, de, hs, he = periods(m)
    fe = factor_events(m, g["fundamentals"], ds, he)
    sma50 = rolling_mean(m.spy_C[None, :], 50)[0]
    with np.errstate(all="ignore"):
        r = np.r_[np.nan, m.spy_C[1:] / m.spy_C[:-1] - 1]
    vol21 = rolling_std(r[None, :], 21)[0]
    vmed = np.array([np.nanmedian(vol21[max(0, t - 252):t + 1]) if t > 60 else np.nan for t in range(len(r))])

    log, res = [], []

    def say(s=""):
        print(s, flush=True)
        log.append(s)

    say("# Value and momentum with a pull-back rule")
    say(f"Tuning {m.dates[ds]}..{m.dates[de]}, holdout {m.dates[hs]}..{m.dates[he]}. Monthly, top {TOP}. "
        "Pass = tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, beat 90%+ of random twins.")

    for strat in ("value", "momentum"):
        ev = fe[strat]
        streak, dd5 = shadow_ok(m, ev, "streak"), shadow_ok(m, ev, "dd5")
        versions = [
            ("no control (reference)", ev, Rules(slots=TOP, hold=MONTH)),
            ("stop 10%", ev, Rules(slots=TOP, hold=MONTH, stop_pct=10.0)),
            ("trailing 10%", ev, Rules(slots=TOP, hold=MONTH, trail_pct=10.0)),
            ("losing-streak brake", [e for e in ev if e.t in streak], Rules(slots=TOP, hold=MONTH)),
            ("drawdown brake 5%", [e for e in ev if e.t in dd5], Rules(slots=TOP, hold=MONTH)),
            ("calm market", [e for e in ev if np.isfinite(vmed[e.t]) and vol21[e.t] < vmed[e.t]], Rules(slots=TOP, hold=MONTH)),
            ("SPY 50-day trend", [e for e in ev if m.spy_C[e.t] > sma50[e.t]], Rules(slots=TOP, hold=MONTH)),
            ("half size + SPY", ev, Rules(slots=2 * TOP, hold=MONTH, park="spy_trend")),
            ("brake + half size", [e for e in ev if e.t in streak], Rules(slots=2 * TOP, hold=MONTH, park="spy_trend")),
        ]
        say(f"\n## {strat}")
        for name, evs, rules in versions:
            row = {"strategy": strat, "version": name}
            say(f"\n### {strat}: {name}")
            for pname, a, b in (("tuning", ds, de), ("holdout", hs, he)):
                fs = forward_stats(m, evs, MONTH, a - 1, b)
                if fs is None:
                    say(f"- {pname}: too few signals")
                    row[pname] = {"passed": False}
                    continue
                rr = simulate(m, evs, rules, a, b, name=name)
                luck = luck_check(m, evs, rules, a, b, seeds=20)
                ok = rr.passed and luck["beat_share"] >= 0.9
                say(f"- {pname}: ${rr.final_equity:,.0f} vs SPY ${rr.spy_equity:,.0f}, DD {rr.max_dd_pct:.1f}%, "
                    f"{rr.trades} trades, twins {luck['beat_share'] * 100:.0f}% -> {'pass' if ok else 'fail'}"
                    f"{': ' + '; '.join(rr.why) if rr.why else ''}")
                row[pname] = {"final": rr.final_equity, "spy": rr.spy_equity, "dd": rr.max_dd_pct,
                              "trades": rr.trades, "twins": luck["beat_share"], "passed": ok}
            row["PASS"] = row["tuning"]["passed"] and row["holdout"]["passed"]
            if row["PASS"]:
                say("  ==> PASSES BOTH")
            res.append(row)

    n = len(res) - 2
    say(f"\n{n} new checks (references excluded); luck bar for t: {math.sqrt(2 * math.log(n + 17)):.2f} "
        f"counting the 17 earlier. Passed tuning: {', '.join(r['strategy'] + ' ' + r['version'] for r in res if r['tuning']['passed']) or 'none'}. "
        f"Passed both: {', '.join(r['strategy'] + ' ' + r['version'] for r in res if r['PASS']) or 'none'}.")
    with open(os.path.join(out, "report.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")
    with open(os.path.join(out, "results.json"), "w") as fh:
        json.dump(res, fh, indent=1, default=float)


if __name__ == "__main__":
    main()
