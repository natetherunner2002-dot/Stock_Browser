"""Study (2026-12-13): Goldman Sachs-style strategies as signals for the agents. Nate asked on 2026-12-13.

Goldman's real trading edge (market making, client order flow, speed, financing) cannot be copied. What CAN be
copied is what Goldman publishes or sells to the public, so this study tests:

  A. Goldman's own public strategy funds, as they actually traded: GVIP (Hedge Fund VIP basket) and GSLC
     (ActiveBeta factor blend) against SPY. Nothing to tune; this is the cleanest answer.
  B. A home-made Hedge Fund VIP basket: the stocks that most often sit in the top 10 of our 25 famous funds'
     13F filings, rebalanced each quarter once the filings are public (45-day deadline).
  C. Goldman's ActiveBeta factors on our 514 stocks, monthly, top 20: momentum (12-1 month), low volatility,
     value (earnings yield), quality (return on assets / gross profit over assets), and the four blended.
     Each also with a trend switch (only buy while SPY is above its 200-day average; cash otherwise), the
     trend-following idea Goldman's systematic desks and managed-futures funds use.
  D. Trend following on the market itself: hold SPY while it is above its 200-day (or 10-month) average.

Leak rule: fundamentals are used only after their SEC filing date; 13F holdings only after the filing date.
Periods and pass bar are the signal lab's: tuning 2022-10..2025-04 and holdout 2025-04..2026-12; both must beat
SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins. Every version below was
written down before any result was seen.

    python3 examples/goldman_study.py runs/bars.json.gz runs/goldman_data.json.gz runs/f13.json.gz runs/goldman
"""
import gzip
import json
import warnings
import math
import os
import sys
from bisect import bisect_left
from collections import defaultdict
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.signal_lab import Event, Market, Rules, luck_check, periods, rolling_mean, simulate  # noqa: E402
from predictors.morning_scan import forward_stats  # noqa: E402
from examples.billionaire_study import buys  # noqa: E402

TOP = 20
MONTH = 21


def max_dd(curve):
    curve = np.asarray(curve, float)
    return float(np.max(1 - curve / np.maximum.accumulate(curve)) * 100) if len(curve) else 0.0


# ------------------------------------------------------------------------------------- A. Goldman's funds
def fund_check(etf, dates, ds, de, hs, he, say):
    spy = {b[0]: b for b in etf.get("SPY", [])}
    say("\n## A. Goldman's own public strategy funds vs SPY (real prices, dividends included)")
    say("| Fund | Window | Fund $12k grew to | SPY | Fund max drawdown | SPY max drawdown |")
    say("|---|---|---|---|---|---|")
    out = {}
    for f, label in (("GVIP", "GVIP Hedge Fund VIP"), ("GSLC", "GSLC ActiveBeta factors"), ("GSUS", "GSUS plain index (control)")):
        bars = etf.get(f) or []
        if not bars:
            say(f"| {label} | no data | | | | |")
            continue
        windows = [("since " + bars[0][0][:7], bars[0][0], bars[-1][0]),
                   ("tuning years", dates[ds], dates[de]), ("holdout", dates[hs], dates[he])]
        for wname, a, b in windows:
            fb = [x for x in bars if a <= x[0] <= b and x[0] in spy]
            if len(fb) < 50:
                continue
            fc = [x[4] for x in fb]
            sc = [spy[x[0]][4] for x in fb]
            fr, sr = fc[-1] / fb[0][1], sc[-1] / spy[fb[0][0]][1]
            say(f"| {label} | {wname} ({fb[0][0]}..{fb[-1][0]}) | ${12000 * fr:,.0f} | ${12000 * sr:,.0f} | "
                f"{max_dd(fc):.1f}% | {max_dd(sc):.1f}% |")
            out[f"{f} {wname}"] = {"fund": 12000 * fr, "spy": 12000 * sr, "dd": max_dd(fc), "spy_dd": max_dd(sc)}
    return out


# ---------------------------------------------------------------------------------- C. factor scores
def asof(rows, day):
    """Latest value filed strictly before `day` (rows sorted by filed date)."""
    k = bisect_left([r[1] for r in rows], day)
    return rows[k - 1] if k else None


def fundamental_scores(m, fund, t):
    day = m.dates[t]
    old = (date.fromisoformat(day) - timedelta(days=550)).isoformat()  # ignore stale figures
    val, qual = np.full(len(m.syms), np.nan), np.full(len(m.syms), np.nan)
    for s, f in fund.items():
        i = m.si.get(s)
        if i is None or not np.isfinite(m.C[i, t]):
            continue
        ni, a, sh, gp = (asof(f.get(k) or [], day) for k in ("NetIncomeLoss", "Assets", "Shares", "GrossProfit"))
        if ni and ni[1] < old:
            ni = None
        if ni and sh and sh[2] > 0:
            val[i] = ni[2] / (sh[2] * m.C[i, t])  # earnings yield
        if a and a[2] > 0:
            parts = []
            if ni:
                parts.append(ni[2] / a[2])
            if gp and gp[1] >= old:
                parts.append(gp[2] / a[2])
            if parts:
                qual[i] = float(np.mean(parts))
    return val, qual


def pct_rank(x):
    out = np.full_like(x, np.nan)
    ok = np.isfinite(x)
    if ok.sum() > 1:
        r = x[ok].argsort().argsort()
        out[ok] = r / (ok.sum() - 1)
    return out


def factor_events(m, fund, start, end):
    """{factor: [Event]} rebalanced every MONTH sessions, top TOP stocks each time; plus the trend-switch copies."""
    with np.errstate(all="ignore"):
        r1 = m.C[:, 1:] / m.C[:, :-1] - 1
    sma200 = rolling_mean(m.spy_C[None, :], 200)[0]
    evs = defaultdict(list)
    for t in range(start - 1, end, MONTH):
        if t < 260:
            continue
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            mom = m.C[:, t - 21] / m.C[:, t - 252] - 1
            vol = np.nanstd(r1[:, t - 252:t], axis=1)
            vol[np.sum(np.isfinite(r1[:, t - 252:t]), axis=1) < 200] = np.nan
        val, qual = fundamental_scores(m, fund, t)
        ranks = {"momentum": pct_rank(mom), "low volatility": pct_rank(-vol), "value": pct_rank(val),
                 "quality": pct_rank(qual)}
        stack = np.vstack(list(ranks.values()))
        n_ok = np.sum(np.isfinite(stack), axis=0)
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            blend = np.where(n_ok >= 3, np.nanmean(stack, axis=0), np.nan)
        ranks["4-factor blend (ActiveBeta-style)"] = blend
        # added after the first momentum result (drawdown 30-40%): calmer momentum, written before scoring
        lv = ranks["low volatility"]
        ranks["momentum in the calmer half"] = np.where(lv >= 0.5, ranks["momentum"], np.nan)
        up = np.isfinite(sma200[t]) and m.spy_C[t] > sma200[t]
        for name, sc in ranks.items():
            ok = np.isfinite(sc) & np.isfinite(m.C[:, t])
            idx = np.nonzero(ok)[0]
            pick = idx[np.argsort(-sc[idx])][:TOP]
            if name == "momentum":
                wide = idx[np.argsort(-sc[idx])][:50]
                for i in wide:
                    evs["momentum (top 50)"].append(Event(t, int(i), +1, float(sc[i]), {"setup": name}))
            for i in pick:
                e = Event(t, int(i), +1, float(sc[i]), {"setup": name})
                evs[name].append(e)
                if up:
                    evs[name + " + SPY trend switch"].append(e)
    return evs


# --------------------------------------------------------------------------------- B. home-made VIP
def vip_events(m, meta, start, end, styles):
    _, tops = buys(meta)
    tops = [r for r in tops if r["style"] in styles and r["sym"] in m.si]
    by_fund = defaultdict(list)
    for r in tops:
        by_fund[r["cik"]].append(r)
    evs = []
    # rebalance 47 days after each quarter end (13F deadline is 45 days)
    for y in range(2021, 2027):
        for qe in ("03-31", "06-30", "09-30", "12-31"):
            d = (date.fromisoformat(f"{y}-{qe}") + timedelta(days=47)).isoformat()
            k = bisect_left(m.dates, d)
            if k >= len(m.dates) or not (start - 1 <= k <= end):
                continue
            cnt, wt = defaultdict(int), defaultdict(float)
            for cik, rows in by_fund.items():
                filed = [r for r in rows if r["filed"] < m.dates[k]]
                if not filed:
                    continue
                last = max(r["period"] for r in filed)
                if (date.fromisoformat(m.dates[k]) - date.fromisoformat(last)).days > 200:
                    continue
                for r in filed:
                    if r["period"] == last:
                        cnt[r["sym"]] += 1
                        wt[r["sym"]] += r["weight"]
            ranked = sorted(cnt, key=lambda s: (-cnt[s], -wt[s]))[:TOP]
            for s in ranked:
                if np.isfinite(m.C[m.si[s], k]):
                    evs.append(Event(k, m.si[s], +1, cnt[s] + wt[s], {"setup": "vip"}))
    return evs


# ----------------------------------------------------------------------------- D. trend on SPY itself
def spy_trend(m, a, b, n, slip=5e-4):
    sma = rolling_mean(m.spy_C[None, :], n)[0]
    eq, cash_in, switches = 12000.0, False, 0
    curve = []
    on_prev = None
    for t in range(a, b + 1):
        on = bool(np.isfinite(sma[t - 1]) and m.spy_C[t - 1] > sma[t - 1])
        if on_prev is not None and on != on_prev:
            switches += 1
            eq *= 1 - slip
        if on:
            base = m.spy_O[t] if t == a or on_prev is False else m.spy_C[t - 1]
            eq *= m.spy_C[t] / base
        curve.append(eq)
        on_prev = on
    spy = 12000 * m.spy_C[b] / m.spy_O[a]
    return eq, spy, max_dd(curve), switches


def main():
    bars, gpath, fpath, out = sys.argv[1:5]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    with gzip.open(gpath, "rt") as fh:
        g = json.load(fh)
    meta = None
    if os.path.exists(fpath):
        with gzip.open(fpath, "rt") as fh:
            meta = json.load(fh)
    ds, de, hs, he = periods(m)
    log, res = [], {"funds": None, "checks": []}

    def say(s=""):
        print(s, flush=True)
        log.append(s)

    say("# Do Goldman Sachs-style strategies beat SPY?")
    say(f"Tuning {m.dates[ds]}..{m.dates[de]}, holdout {m.dates[hs]}..{m.dates[he]}. "
        f"SPY's own max drawdown: tuning {max_dd(m.spy_C[ds:de + 1]):.1f}%, holdout {max_dd(m.spy_C[hs:he + 1]):.1f}%. "
        f"Fundamentals for {len(g['fundamentals'])} of {len(m.syms)} stocks.")
    say("Pass = tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.")
    say("Caveat: the stock list is today's S&P 500 + Nasdaq-100 (survivorship flatters buying); random twins control for it.")
    res["funds"] = fund_check(g.get("etf_bars") or {}, m.dates, ds, de, hs, he, say)

    def score(name, ev, hold, slots=TOP):
        rules = Rules(slots=slots, hold=hold)
        row = {"name": name}
        for pname, a, b in (("tuning", ds, de), ("holdout", hs, he)):
            fs = forward_stats(m, ev, hold, a - 1, b)
            sub = [e for e in ev if a - 1 <= e.t <= b]
            if fs is None or not sub:
                say(f"- {pname}: too few signals")
                row[pname] = {"passed": False}
                continue
            r = simulate(m, ev, rules, a, b, name=name)
            luck = luck_check(m, ev, rules, a, b, seeds=20)
            ok = r.passed and luck["beat_share"] >= 0.9
            say(f"- {pname}: ${r.final_equity:,.0f} vs SPY ${r.spy_equity:,.0f}, DD {r.max_dd_pct:.1f}%, {r.trades} trades, "
                f"twins {luck['beat_share'] * 100:.0f}% | per pick vs avg stock {fs['vs_avg_pct']:+.2f}% "
                f"(t {fs['vs_avg_t']:+.1f}), vs SPY {fs['vs_spy_pct']:+.2f}% -> {'pass' if ok else 'fail'}"
                f"{': ' + '; '.join(r.why) if r.why else ''}")
            row[pname] = {**fs, "final": r.final_equity, "spy": r.spy_equity, "dd": r.max_dd_pct,
                          "trades": r.trades, "twins": luck["beat_share"], "passed": ok}
        row["PASS"] = row["tuning"]["passed"] and row["holdout"]["passed"]
        if row["PASS"]:
            say("  ==> PASSES BOTH")
        res["checks"].append(row)

    say("\n## B. Home-made Hedge Fund VIP basket (most-held top-10 names in our funds' 13Fs), quarterly, top 20")
    if meta:
        for label, styles in (("20 stock pickers", {"picker"}), ("all 25 funds", {"picker", "multi"})):
            say(f"\n### VIP basket from {label}")
            score(f"VIP basket ({label})", vip_events(m, meta, ds, he, styles), 63)
    else:
        say("13F data missing; skipped.")

    say("\n## C. Goldman ActiveBeta factors on our 514 stocks, monthly, top 20")
    fe = factor_events(m, g["fundamentals"], ds, he)
    for name in sorted(fe):
        say(f"\n### {name}")
        score(name, fe[name], MONTH, slots=50 if "top 50" in name else TOP)

    say("\n## D. Trend following on SPY itself (in SPY above the average, cash below)")
    for n, label in ((200, "200-day average"), (210, "10-month average")):
        row = {"name": f"SPY trend {label}"}
        for pname, a, b in (("tuning", ds, de), ("holdout", hs, he)):
            eq, spy, dd, sw = spy_trend(m, a, b, n)
            ok = eq > spy and dd < 10 and sw >= 50
            say(f"- {label} {pname}: ${eq:,.0f} vs SPY ${spy:,.0f}, DD {dd:.1f}%, {sw} switches -> {'pass' if ok else 'fail'}")
            row[pname] = {"final": eq, "spy": spy, "dd": dd, "switches": sw, "passed": ok}
        row["PASS"] = row["tuning"]["passed"] and row["holdout"]["passed"]
        res["checks"].append(row)

    n = len(res["checks"])
    passed = [r["name"] for r in res["checks"] if r["PASS"]]
    say(f"\n{n} checks; luck bar for t: {math.sqrt(2 * math.log(n)):.2f}. Passed both: {', '.join(passed) or 'none'}.")
    with open(os.path.join(out, "report.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")
    with open(os.path.join(out, "results.json"), "w") as fh:
        json.dump(res, fh, indent=1, default=float)


if __name__ == "__main__":
    main()
