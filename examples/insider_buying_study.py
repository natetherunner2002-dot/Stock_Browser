"""Study (2026-12-11): company insider BUYING as a "follow the money" signal for Chase. Nate picked this on 2026-12-11.

When officers, directors or 10% owners buy their own company's stock in the open market they must file a Form 4
within 2 business days, so the news is fresh (Congress takes 30-45 days). Do those stocks beat SPY afterwards?

Data: examples/fetch_insider.py (SEC Form 4 purchases, code "P", plain Form 4 only).
Leak rule: EDGAR accepts filings until 10 PM ET, so a filing dated D is public by the evening of D. The signal is
"decided" at day D's close (the first session on or after D) and bought at the NEXT open (D+1). One labelled
"impossible" row buys on the trade date instead, to show what the 2-day delay costs.
Periods: the signal lab's tuning years (about 2022-10..2025-04) and holdout (2025-04..2026-12). A version only
counts if it passes the tuning years AND the holdout (beat SPY after costs, 50+ trades, drawdown under 10%,
beat 90%+ of random twins). All versions below were written down before any result was seen.

    python3 examples/insider_buying_study.py runs/bars.json.gz runs/insider_buys.json.gz runs/insider
"""
import gzip
import json
import math
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.signal_lab import Event, Market, Rules, luck_check, periods, reaction_index, simulate  # noqa: E402
from predictors.morning_scan import forward_stats  # noqa: E402

CEO_CFO = re.compile(r"\bCEO\b|Chief Executive|\bCFO\b|Chief Financial|Principal Executive|Principal Financial", re.I)


def load(path):
    with gzip.open(path, "rt") as fh:
        d = json.load(fh)
    rows = [r for r in d["buys"] if r.get("filed") and r.get("value", 0) > 0]
    for r in rows:
        prior = (r.get("own_after") or 0) - (r.get("shares") or 0)
        r["own_up"] = (r["shares"] / prior) if prior > 0 else math.inf  # share of the stake added
        r["ceo_cfo"] = bool(CEO_CFO.search(r.get("title") or ""))
        rel = r.get("rel") or ""
        r["officer"] = "Officer" in rel or r["ceo_cfo"]
        r["director"] = "Director" in rel
        r["ten_pct"] = "TenPercent" in rel
        if not r.get("traded") or r["traded"] > r["filed"]:
            r["traded"] = r["filed"]
    return d, rows


def day_num(s):
    return date.fromisoformat(s).toordinal()


def mark_clusters(rows, days=30):
    """n_insiders: distinct insiders who filed buys of the same stock in the `days` calendar days up to this filing."""
    by = defaultdict(list)
    for r in rows:
        by[r["sym"]].append(r)
    for rs in by.values():
        rs.sort(key=lambda r: r["filed"])
        for r in rs:
            f = day_num(r["filed"])
            r["n_insiders"] = len({x["owner_cik"] or x["who"] for x in rs if 0 <= f - day_num(x["filed"]) <= days})


def events(m, rows, when="filed", keep=lambda r: True, extra=None):
    out, seen = [], set()
    for r in rows:
        if r["sym"] not in m.si or not keep(r):
            continue
        # filed: the session on/after the filing date (public that evening), bought next open.
        # traded (impossible): known at the trade-date close.
        t = reaction_index(m.dates, r[when], after_close=False)
        if t is None:
            continue
        s = m.si[r["sym"]]
        if extra and not extra(s, t):
            continue
        key = (s, t)
        if key in seen:
            continue
        seen.add(key)
        out.append(Event(t, s, +1, float(r["value"]), {"setup": "insider", "who": r["who"]}))
    return out


def main():
    bars, path, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    meta, rows = load(path)
    # broken price history (share-class changes, see the congress study): drop stocks with a >60% one-day jump
    with np.errstate(all="ignore"):
        jump = np.nanmax(np.abs(m.C[:, 1:] / m.C[:, :-1] - 1), axis=1)
    bad = {m.syms[i] for i in np.nonzero(jump > 0.6)[0]}
    rows = [r for r in rows if r["sym"] in m.si and r["sym"] not in bad]
    mark_clusters(rows)
    ds, de, hs, he = periods(m)
    log, res = [], []

    def say(s=""):
        print(s, flush=True)
        log.append(s)

    delays = sorted(day_num(r["filed"]) - day_num(r["traded"]) for r in rows)
    say("# Chase: does buying what company insiders buy beat SPY?")
    say(f"Source: {meta['source']} ({meta['periods'][0]}..{meta['periods'][-1]}). {len(rows)} open-market purchase filings "
        f"in our 514-stock list ({len({r['sym'] for r in rows})} stocks, {len({r['owner_cik'] or r['who'] for r in rows})} insiders). "
        f"Median delay trade -> filing: {delays[len(delays) // 2]} days.")
    say(f"Tuning {m.dates[ds]}..{m.dates[de]}, holdout {m.dates[hs]}..{m.dates[he]}. "
        f"Dropped for broken price history: {', '.join(sorted(bad)) or 'none'}.")
    say("Rule to pass: tuning AND holdout both beat SPY after costs with 50+ trades, drawdown under 10%, and beat 90%+ of random twins.")

    C = m.C
    with np.errstate(all="ignore"):
        ret21 = np.full_like(C, np.nan)
        ret21[:, 21:] = C[:, 21:] / C[:, :-21] - 1

    variants = [
        ("all insider buys", dict()),
        ("buys $100k+", dict(keep=lambda r: r["value"] >= 100_000)),
        ("buys $1M+", dict(keep=lambda r: r["value"] >= 1_000_000)),
        ("CEO/CFO buys", dict(keep=lambda r: r["ceo_cfo"])),
        ("CEO/CFO buys $100k+", dict(keep=lambda r: r["ceo_cfo"] and r["value"] >= 100_000)),
        ("any officer buys", dict(keep=lambda r: r["officer"])),
        ("director-only buys", dict(keep=lambda r: r["director"] and not r["officer"])),
        ("no 10% owners (funds)", dict(keep=lambda r: not r["ten_pct"])),
        ("2+ insiders within 30 days", dict(keep=lambda r: r["n_insiders"] >= 2)),
        ("3+ insiders within 30 days", dict(keep=lambda r: r["n_insiders"] >= 3)),
        ("stake raised 10%+", dict(keep=lambda r: r["own_up"] >= 0.10)),
        ("bought after a 10%+ 1-month drop", dict(extra=lambda s, t: ret21[s, t] <= -0.10)),
        ("IMPOSSIBLE: bought on the trade date", dict(when="traded")),
    ]
    holds = {"1 week": 5, "1 month": 21, "3 months": 63}
    n = 0
    for name, kw in variants:
        ev = events(m, rows, **kw)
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
                ok = r.passed and luck["beat_share"] >= 0.9
                ok_all &= ok
                if fs is None:
                    say(f"{hname:<9} {pname:<8} too few signals")
                    ok_all = False
                    continue
                say(f"{hname:<9} {pname:<8} ${r.final_equity:,.0f} vs SPY ${r.spy_equity:,.0f}, DD {r.max_dd_pct:.1f}%, "
                    f"{r.trades} trades, twins {luck['beat_share'] * 100:.0f}% | per pick vs avg stock "
                    f"{fs['vs_avg_pct']:+.2f}% (t {fs['vs_avg_t']:+.1f}), vs SPY {fs['vs_spy_pct']:+.2f}% "
                    f"-> {'pass' if ok else 'fail'}{': ' + '; '.join(r.why) if r.why else ''}")
                row[pname] = {**fs, "final": r.final_equity, "spy": r.spy_equity, "dd": r.max_dd_pct,
                              "trades": r.trades, "twins": luck["beat_share"], "passed": ok}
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
