"""Study (2026-12-11): Chase's "follow the money" idea. Do stocks that members of Congress BUY keep beating SPY
after the trade becomes public? Nate picked this on 2026-12-11.

Data: CapitolStockWatch open dataset (CC BY 4.0, House + Senate STOCK Act filings), only 2026 filings are
published there, so this is about 11 months of history and there is no separate holdout.
Leak rule: a trade is only known after its filing date. The decision is made at the close of the first session
AFTER the filing date and bought at the next open. One labelled "impossible" row buys on the trade date instead,
to show how much the 30-45 day disclosure delay costs.

All variants were written down before any result was seen.

    python3 examples/congress_trades_study.py runs/bars.json.gz runs/congress_trades_2026.csv runs/congress
"""
import csv
import json
import math
import os
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.signal_lab import Event, Market, Rules, luck_check, reaction_index, simulate  # noqa: E402
from predictors.morning_scan import forward_stats  # noqa: E402


def load(path):
    rows = []
    with open(path) as fh:
        for r in csv.DictReader(fh):
            if r["security_type"] != "stock" or r["transaction_type"] != "Purchase":
                continue
            if not r["ticker"] or not r["filing_date"] or not r["transaction_date"]:
                continue
            rows.append({"sym": r["ticker"].strip().upper().replace(".", "-"), "who": r["filer_name"],
                         "chamber": r["chamber"], "filed": r["filing_date"][:10], "traded": r["transaction_date"][:10],
                         "amt": float(r["amount_min_usd"] or 0), "delay": int(r["disclosure_delay_days"] or 0)})
    return rows


def events(m, rows, when="filed", keep=lambda r: True, score=lambda r: r["amt"]):
    out, seen = [], set()
    for r in rows:
        if r["sym"] not in m.si or not keep(r):
            continue
        t = reaction_index(m.dates, r[when], after_close=(when == "filed"))  # filed: the next session's close
        if t is None:
            continue
        key = (r["sym"], t)
        if key in seen:
            continue
        seen.add(key)
        out.append(Event(t, m.si[r["sym"]], +1, score(r), {"setup": "congress", "who": r["who"]}))
    return out


def main():
    bars, path, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    rows = load(path)
    # bad price history: a one-day close move over 60% in 2026 is a share-class change, not a real move
    # (AZN switched from ADRs to ordinary shares on 2026-02-02 and its price "doubled" overnight)
    import numpy as np
    t26 = reaction_index(m.dates, "2026-01-02", False)
    with np.errstate(all="ignore"):
        jump = np.nanmax(np.abs(m.C[:, t26:] / m.C[:, t26 - 1:-1] - 1), axis=1)
    bad = {m.syms[i] for i in np.nonzero(jump > 0.6)[0]}
    rows = [r for r in rows if r["sym"] not in bad]
    log, res = [], []

    def say(s=""):
        print(s, flush=True)
        log.append(s)

    in_u = [r for r in rows if r["sym"] in m.si]
    start = reaction_index(m.dates, "2026-01-02", False)
    end = len(m.dates) - 1
    delays = sorted(r["delay"] for r in in_u)
    say("# Chase: does buying what Congress buys beat SPY?")
    say(f"{len(rows)} stock purchases filed in 2026; {len(in_u)} are in our 514-stock list "
        f"({len({r['sym'] for r in in_u})} different stocks, {len({r['who'] for r in in_u})} members). "
        f"Median delay trade -> filing: {delays[len(delays) // 2]} days. Window {m.dates[start]}..{m.dates[end]}.")
    say(f"Dropped for broken price history: {', '.join(sorted(bad)) or 'none'}.")

    # cluster: 2+ different members bought the same stock, filings within 30 days
    by_sym = defaultdict(list)
    for r in in_u:
        by_sym[r["sym"]].append(r)
    cluster = set()
    for sym, rs in by_sym.items():
        for r in rs:
            others = {x["who"] for x in rs if x["who"] != r["who"] and 0 <= (
                time.mktime(time.strptime(r["filed"], "%Y-%m-%d")) - time.mktime(time.strptime(x["filed"], "%Y-%m-%d"))) <= 30 * 86400}
            if others:
                cluster.add(id(r))

    variants = [
        ("all purchases", dict()),
        ("purchases $15k+", dict(keep=lambda r: r["amt"] >= 15001)),
        ("purchases $50k+", dict(keep=lambda r: r["amt"] >= 50001)),
        ("2+ members bought within 30 days", dict(keep=lambda r: id(r) in cluster)),
        ("filed fast (within 10 days)", dict(keep=lambda r: r["delay"] <= 10)),
        ("senate only", dict(keep=lambda r: r["chamber"] == "senate")),
        ("IMPOSSIBLE: bought on the trade date", dict(when="traded")),
    ]
    holds = {"1 week": (5, Rules(slots=20, hold=5)), "1 month": (21, Rules(slots=20, hold=21)),
             "3 months": (63, Rules(slots=20, hold=63))}
    n = 0
    for name, kw in variants:
        ev = events(m, rows, **kw)
        say(f"\n## {name} ({len(ev)} signals)")
        for hname, (h, rules) in holds.items():
            n += 1
            fs = forward_stats(m, ev, h, start - 1, end)
            r = simulate(m, ev, rules, start, end, name=f"{name} {hname}")
            luck = luck_check(m, ev, rules, start, end, seeds=20)
            if fs is None:
                say(f"{hname:<9} too few signals")
                continue
            say(f"{hname:<9} list: picks {fs['pick_pct']:+.2f}%/trade vs SPY {fs['spy_pct']:+.2f}% (diff {fs['vs_spy_pct']:+.2f}%, "
                f"t {fs['vs_spy_t']:+.1f}) vs avg stock {fs['vs_avg_pct']:+.2f}% (t {fs['vs_avg_t']:+.1f})")
            say(f"{'':<9} $12k account: ${r.final_equity:,.0f} vs SPY ${r.spy_equity:,.0f}, DD {r.max_dd_pct:.1f}% "
                f"(SPY {r.spy_max_dd_pct:.1f}%), {r.trades} trades, beat {luck['beat_share'] * 100:.0f}% of random twins"
                f" -> {'PASS' if r.passed and luck['beat_share'] >= 0.9 else 'fail'}{': ' + '; '.join(r.why) if r.why else ''}")
            res.append({"variant": name, "hold": hname, **fs, "final": r.final_equity, "spy": r.spy_equity,
                        "dd": r.max_dd_pct, "trades": r.trades, "twins": luck["beat_share"], "passed": r.passed})
    say(f"\n{n} checks; luck bar for t: {math.sqrt(2 * math.log(n)):.2f}")
    with open(os.path.join(out, "rows.json"), "w") as fh:
        json.dump(res, fh, indent=1, default=float)
    with open(os.path.join(out, "log.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f}s")
