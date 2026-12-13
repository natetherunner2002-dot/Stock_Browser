"""Study (2026-12-13): Chase's congress lead on 4+ years instead of 11 months. Nate asked to look again at
"following politics" on 2026-12-13.

The 2026-12-11 study only had 2026 filings and found one lead: buy a stock once 2+ different members of
Congress bought it (filings within 30 days), hold 1 week or 1 month. That rule was found ON 2026, so the
years before 2026 are a true out-of-sample test for it. This study also runs every variant on the signal
lab's usual tuning years (2022-10..2025-04) and holdout (2025-04..2026-12).

Leak rule (same as before): a trade counts from the close of the first session AFTER its filing date and
is bought at the next open. One labelled "impossible" row buys on the trade date.
All variants were written down before any result was seen.

    python3 examples/congress_history_study.py runs/bars.json.gz runs/congress_history.json.gz runs/congress_hist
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


def load(path):
    with gzip.open(path, "rt") as fh:
        d = json.load(fh)
    rows = []
    for r in d["rows"]:
        if r["side"] != "buy":
            continue
        try:
            f, t = dn(r["filed"]), dn(r["traded"])
        except ValueError:
            continue
        if t > f or f - t > 400:  # typo dates
            continue
        r["delay"] = f - t
        rows.append(r)
    return d, rows


def mark(rows, days=30):
    by = defaultdict(list)
    for r in rows:
        by[r["sym"]].append(r)
    for rs in by.values():
        rs.sort(key=lambda r: r["filed"])
        for r in rs:
            f = dn(r["filed"])
            win = [x for x in rs if 0 <= f - dn(x["filed"]) <= days]
            r["n_members"] = len({x["who"] for x in win})
            r["parties"] = len({x["party"] for x in win if x.get("party") in ("D", "R")})


def events(m, rows, when="filed", keep=lambda r: True):
    out, seen = [], set()
    for r in rows:
        if r["sym"] not in m.si or not keep(r):
            continue
        t = reaction_index(m.dates, r[when], after_close=(when == "filed"))
        if t is None:
            continue
        key = (r["sym"], t)
        if key in seen:
            continue
        seen.add(key)
        out.append(Event(t, m.si[r["sym"]], +1, r["amt"], {"setup": "congress", "who": r["who"]}))
    return out


def main():
    bars, path, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    meta, rows = load(path)
    with np.errstate(all="ignore"):
        jump = np.nanmax(np.abs(m.C[:, 1:] / m.C[:, :-1] - 1), axis=1)
    bad = {m.syms[i] for i in np.nonzero(jump > 0.6)[0]}
    rows = [r for r in rows if r["sym"] in m.si and r["sym"] not in bad]
    mark(rows)
    ds, de, hs, he = periods(m)
    pre = reaction_index(m.dates, "2026-01-01", False) - 1  # last session of 2025
    windows = [("tuning", ds, de), ("holdout", hs, he), ("before 2026", ds, pre), ("2026", pre + 1, he)]
    log, res = [], []

    def say(s=""):
        print(s, flush=True)
        log.append(s)

    span = [r for r in rows if r["filed"] >= m.dates[ds - 30]]
    delays = sorted(r["delay"] for r in span)
    say("# Chase: congress buys on 4+ years of filings")
    say(f"Source: {meta['source']}. {len(span)} stock purchases in our 514-stock list filed since {m.dates[ds - 30]} "
        f"({len({r['sym'] for r in span})} stocks, {len({r['who'] for r in span})} members). "
        f"Median delay trade -> filing: {delays[len(delays) // 2]} days.")
    say(f"Windows: tuning {m.dates[ds]}..{m.dates[de]}, holdout {m.dates[hs]}..{m.dates[he]}; "
        f"'before 2026' {m.dates[ds]}..{m.dates[pre]} is out-of-sample for the 2026 lead. "
        f"Dropped for broken price history: {', '.join(sorted(bad)) or 'none'}.")
    say("Pass = beat SPY after costs, 50+ trades, drawdown under 10%, beat 90%+ of random twins; a signal needs "
        "tuning AND holdout. The 2026 lead needs 'before 2026' too.")

    variants = [
        ("all purchases", dict()),
        ("purchases $15k+", dict(keep=lambda r: r["amt"] >= 15001)),
        ("purchases $50k+", dict(keep=lambda r: r["amt"] >= 50001)),
        ("2+ members within 30 days (the 2026 lead)", dict(keep=lambda r: r["n_members"] >= 2)),
        ("3+ members within 30 days", dict(keep=lambda r: r["n_members"] >= 3)),
        ("2+ members, both parties", dict(keep=lambda r: r["n_members"] >= 2 and r["parties"] == 2)),
        ("filed fast (within 10 days)", dict(keep=lambda r: r["delay"] <= 10)),
        ("senate only", dict(keep=lambda r: r["chamber"] == "senate")),
        ("IMPOSSIBLE: bought on the trade date", dict(when="traded")),
    ]
    holds = {"1 week": 5, "1 month": 21, "3 months": 63}
    n = 0
    for name, kw in variants:
        ev = events(m, rows, **kw)
        say(f"\n## {name} ({sum(ds <= e.t <= de for e in ev)} tuning / {sum(hs <= e.t <= he for e in ev)} holdout signals)")
        for hname, h in holds.items():
            n += 1
            rules = Rules(slots=20, hold=h)
            row = {"variant": name, "hold": hname}
            for pname, a, b in windows:
                fs = forward_stats(m, ev, h, a - 1, b)
                if fs is None:
                    say(f"{hname:<9} {pname:<12} too few signals")
                    row[pname] = {"passed": False}
                    continue
                r = simulate(m, ev, rules, a, b, name=f"{name} {hname}")
                luck = luck_check(m, ev, rules, a, b, seeds=20)
                ok = r.passed and luck["beat_share"] >= 0.9
                say(f"{hname:<9} {pname:<12} ${r.final_equity:,.0f} vs SPY ${r.spy_equity:,.0f}, DD {r.max_dd_pct:.1f}%, "
                    f"{r.trades} trades, twins {luck['beat_share'] * 100:.0f}% | per pick vs avg stock "
                    f"{fs['vs_avg_pct']:+.2f}% (t {fs['vs_avg_t']:+.1f}), vs SPY {fs['vs_spy_pct']:+.2f}% "
                    f"-> {'pass' if ok else 'fail'}{': ' + '; '.join(r.why) if r.why else ''}")
                row[pname] = {**fs, "final": r.final_equity, "spy": r.spy_equity, "dd": r.max_dd_pct,
                              "trades": r.trades, "twins": luck["beat_share"], "passed": ok}
            row["PASS"] = row["tuning"]["passed"] and row["holdout"]["passed"]
            if row["PASS"]:
                say(f"{'':<9} ==> PASSES TUNING AND HOLDOUT")
            res.append(row)
    say(f"\n{n} checks; luck bar for t: {math.sqrt(2 * math.log(n)):.2f}")
    say(f"Passed tuning: {', '.join(r['variant'] + ' / ' + r['hold'] for r in res if r['tuning']['passed']) or 'none'}")
    say(f"Passed tuning AND holdout: {', '.join(r['variant'] + ' / ' + r['hold'] for r in res if r['PASS']) or 'none'}")
    lead = [r for r in res if r["variant"].startswith("2+ members within")]
    say("The 2026 lead before 2026: " + "; ".join(
        f"{r['hold']} {'pass' if r['before 2026']['passed'] else 'fail'}" for r in lead))
    with open(os.path.join(out, "results.json"), "w") as fh:
        json.dump(res, fh, indent=1, default=float)
    with open(os.path.join(out, "report.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f}s")
