"""Study (2026-12-13): "what billionaires buy" as a Chase signal. Nate asked on 2026-12-13.

Famous investors (Buffett, Ackman, Druckenmiller, Tepper, Burry, Icahn...) must file a 13F within 45 days
after each quarter end, listing their US stock positions. Copy the buys after the filing is public: do those
stocks beat SPY?

Data: examples/fetch_13f.py (SEC EDGAR originals, CUSIPs mapped to tickers with OpenFIGI).
A buy = a stock that is new in the fund's 13F, or whose share count rose, versus the fund's previous 13F
(share counts are adjusted for stock splits using the price implied by each filing).
Leak rule: 13F filing times are not kept, so a filing dated D is acted on at the close of the session AFTER D
and bought at the next open. One labelled "impossible" row buys at the quarter end instead (what the 45-day
delay costs). Periods: the signal lab's tuning years (2022-10..2025-04) and holdout (2025-04..2026-12).
Pass = both periods beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.
All versions below were written down before any result was seen.

    python3 examples/billionaire_study.py runs/bars.json.gz runs/f13.json.gz runs/f13
"""
import gzip
import json
import math
import os
import sys
import time
from collections import defaultdict
from datetime import date

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.signal_lab import Event, Market, Rules, luck_check, periods, reaction_index, simulate  # noqa: E402
from predictors.morning_scan import forward_stats  # noqa: E402


def dn(s):
    return date.fromisoformat(s).toordinal()


def split_factor(p_prev, p_now):
    """Shares multiplier between two filings when the implied price jumped like a stock split (2:1, 3:1, 10:1...)."""
    if not (p_prev > 0 and p_now > 0):
        return 1.0
    q = p_prev / p_now
    if q >= 1.8:
        k = round(q)
        return float(k) if abs(q - k) / q < 0.15 else 1.0
    if q <= 0.55:
        k = round(1 / q)
        return 1.0 / k if abs(1 / q - k) * q < 0.15 else 1.0
    return 1.0


def buys(meta):
    """One row per (fund filing, ticker) that is new or bigger than in the fund's previous filing."""
    tick = meta["tickers"]
    by_fund = defaultdict(list)
    for f in meta["filings"]:
        by_fund[f["cik"]].append(f)
    out, tops = [], []
    for cik, fl in by_fund.items():
        style = meta["funds"][cik]["style"]
        fl.sort(key=lambda f: (f["period"], f["filed"]))
        # one filing per quarter: keep the first original filed for each period
        seen, uniq = set(), []
        for f in fl:
            if f["period"] not in seen:
                seen.add(f["period"])
                uniq.append(f)
        prev = None
        for f in uniq:
            mult = 1000.0 if f["filed"] < "2023-01-03" else 1.0  # values were in $1000s before 2023
            pos = defaultdict(lambda: [0.0, 0.0])
            for cu, p in f["pos"].items():
                s = tick.get(cu)
                if s:
                    pos[s][0] += p["shares"]
                    pos[s][1] += p["value"] * mult
            total = sum(v for _, v in pos.values()) or 1.0
            ranked = sorted(pos.items(), key=lambda kv: -kv[1][1])
            for s, (sh, val) in ranked[:10]:
                tops.append({"cik": cik, "style": style, "sym": s, "filed": f["filed"], "period": f["period"],
                             "weight": val / total})
            if prev is not None and dn(f["period"]) - dn(prev["period"]) <= 100:
                for s, (sh, val) in pos.items():
                    psh, pval = prev["pos"].get(s, (0.0, 0.0))
                    if psh > 0:
                        psh *= split_factor(pval / psh, val / sh if sh else 0)
                    up = math.inf if psh <= 0 else sh / psh - 1
                    if up <= 0.0:
                        continue
                    out.append({"cik": cik, "style": style, "sym": s, "filed": f["filed"], "period": f["period"],
                                "new": psh <= 0, "up": up, "weight": val / total})
            prev = {"period": f["period"], "pos": {s: tuple(v) for s, v in pos.items()}}
    return out, tops


def mark_consensus(rows):
    """n_funds: distinct picker funds with a new position or a 25%+ add in the same stock for the same quarter,
    counting only filings made on or before this one."""
    by = defaultdict(list)
    for r in rows:
        if r["style"] == "picker" and (r["new"] or r["up"] >= 0.25):
            by[(r["sym"], r["period"])].append(r)
    for r in rows:
        grp = by.get((r["sym"], r["period"]), [])
        r["n_funds"] = len({x["cik"] for x in grp if x["filed"] <= r["filed"]})


def events(m, rows, when="filed", keep=lambda r: True):
    out, seen = [], set()
    for r in sorted(rows, key=lambda r: r[when]):
        if r["sym"] not in m.si or not keep(r):
            continue
        t = reaction_index(m.dates, r[when], after_close=(when == "filed"))
        if t is None:
            continue
        key = (r["sym"], t)
        if key in seen:
            continue
        seen.add(key)
        out.append(Event(t, m.si[r["sym"]], +1, float(r["weight"]), {"setup": "13f", "who": r["cik"]}))
    return out


def main():
    bars, path, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    with gzip.open(path, "rt") as fh:
        meta = json.load(fh)
    rows, tops = buys(meta)
    with np.errstate(all="ignore"):
        jump = np.nanmax(np.abs(m.C[:, 1:] / m.C[:, :-1] - 1), axis=1)
    bad = {m.syms[i] for i in np.nonzero(jump > 0.6)[0]}
    rows = [r for r in rows if r["sym"] in m.si and r["sym"] not in bad]
    tops = [r for r in tops if r["sym"] in m.si and r["sym"] not in bad]
    mark_consensus(rows)
    ds, de, hs, he = periods(m)
    log, res = [], []

    def say(s=""):
        print(s, flush=True)
        log.append(s)

    funds = meta["funds"]
    nf = defaultdict(int)
    for f in meta["filings"]:
        nf[f["cik"]] += 1
    delays = sorted(dn(r["filed"]) - dn(r["period"]) for r in rows)
    say("# Chase: does buying what famous investors buy (13F) beat SPY?")
    say(f"Source: {meta['source']}. {len(meta['filings'])} quarterly filings from {len(nf)} funds; "
        f"{len(meta['tickers'])} CUSIPs mapped to tickers. {len(rows)} buys (new or bigger positions) in our "
        f"514-stock list. Median delay quarter end -> filing: {delays[len(delays) // 2] if delays else '?'} days.")
    say("Funds: " + ", ".join(f"{v['who']} ({nf.get(k, 0)})" for k, v in funds.items()) + ".")
    say(f"Tuning {m.dates[ds]}..{m.dates[de]}, holdout {m.dates[hs]}..{m.dates[he]}. "
        f"Dropped for broken price history: {', '.join(sorted(bad)) or 'none'}.")
    say("Pass = tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.")

    P = lambda r: r["style"] == "picker"  # noqa: E731
    conv = lambda r: P(r) and r["weight"] >= 0.03 and (r["new"] or r["up"] >= 0.25)  # noqa: E731
    variants = [
        ("stock pickers: new positions", dict(keep=lambda r: P(r) and r["new"])),
        ("stock pickers: new or added 50%+", dict(keep=lambda r: P(r) and (r["new"] or r["up"] >= 0.5))),
        ("stock pickers: conviction buys (3%+ of fund)", dict(keep=conv)),
        ("2+ stock pickers bought the same quarter", dict(keep=lambda r: P(r) and r["n_funds"] >= 2)),
        ("stock pickers: top-10 holdings (clone)", dict(rows=tops, keep=P)),
        ("Buffett (Berkshire) buys", dict(keep=lambda r: r["cik"] == "0001067983")),
        ("multi-strategy funds: new positions, names pickers also held (control)", dict(keep=lambda r: r["style"] == "multi" and r["new"])),
        ("IMPOSSIBLE: conviction buys at the quarter end", dict(keep=conv, when="period")),
    ]
    holds = {"1 month": 21, "3 months": 63, "6 months": 126}
    n = 0
    for name, kw in variants:
        src = kw.pop("rows", rows)
        ev = events(m, src, **kw)
        say(f"\n## {name} ({sum(ds <= e.t <= de for e in ev)} tuning / {sum(hs <= e.t <= he for e in ev)} holdout signals)")
        for hname, h in holds.items():
            n += 1
            rules = Rules(slots=20, hold=h)
            row = {"variant": name, "hold": hname}
            for pname, a, b in (("tuning", ds, de), ("holdout", hs, he)):
                fs = forward_stats(m, ev, h, a - 1, b)
                if fs is None:
                    say(f"{hname:<9} {pname:<8} too few signals")
                    row[pname] = {"passed": False}
                    continue
                r = simulate(m, ev, rules, a, b, name=f"{name} {hname}")
                luck = luck_check(m, ev, rules, a, b, seeds=20)
                ok = r.passed and luck["beat_share"] >= 0.9
                say(f"{hname:<9} {pname:<8} ${r.final_equity:,.0f} vs SPY ${r.spy_equity:,.0f}, DD {r.max_dd_pct:.1f}%, "
                    f"{r.trades} trades, twins {luck['beat_share'] * 100:.0f}% | per pick vs avg stock "
                    f"{fs['vs_avg_pct']:+.2f}% (t {fs['vs_avg_t']:+.1f}), vs SPY {fs['vs_spy_pct']:+.2f}% "
                    f"-> {'pass' if ok else 'fail'}{': ' + '; '.join(r.why) if r.why else ''}")
                row[pname] = {**fs, "final": r.final_equity, "spy": r.spy_equity, "dd": r.max_dd_pct,
                              "trades": r.trades, "twins": luck["beat_share"], "passed": ok}
            row["PASS"] = row["tuning"]["passed"] and row["holdout"]["passed"]
            if row["PASS"]:
                say(f"{'':<9} ==> PASSES BOTH")
            res.append(row)
    say(f"\n{n} checks; luck bar for t: {math.sqrt(2 * math.log(n)):.2f}")
    say(f"Passed tuning: {', '.join(r['variant'] + ' / ' + r['hold'] for r in res if r['tuning']['passed']) or 'none'}")
    say(f"Passed tuning AND holdout: {', '.join(r['variant'] + ' / ' + r['hold'] for r in res if r['PASS']) or 'none'}")
    with open(os.path.join(out, "results.json"), "w") as fh:
        json.dump(res, fh, indent=1, default=float)
    with open(os.path.join(out, "report.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f}s")
