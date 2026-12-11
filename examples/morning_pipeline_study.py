"""Study (2026-12-11): Nate's morning pipeline, step 1. Cameron + Dillon rank ~500 stocks each night, the top 10
go to Matthew and Patrick at 9:00 AM ET, Taylor buys the survivors. Before any AI is paid for: does a free
ranking's daily top 10 beat SPY over the next day or the next week?

Every score in predictors/morning_scan.SCORES was written down before any result was seen, and every one is
reported on both the tuning years and the holdout (no picking the winner after looking).

    python3 examples/morning_pipeline_study.py runs/bars.json.gz runs/news.json.gz runs/morning_pipeline
"""
import gzip
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.signal_lab import Market, Rules, luck_check, periods, simulate  # noqa: E402
from predictors import morning_scan as MS  # noqa: E402

HOLDS = {  # name: (hold sessions, Rules)
    "next day": (1, Rules(slots=10, hold=1)),
    "next week": (5, Rules(slots=50, hold=5, max_new_per_day=10)),
}


def main():
    bars, news_path, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    with gzip.open(news_path, "rt") as fh:
        news = json.load(fh)["news"]
    cnt, first_news = MS.news_counts(m, news)
    ds, de, hs, he = periods(m)
    ns = next(i for i, d in enumerate(m.dates) if d >= first_news) + 1  # first full 24h of headlines
    log, rows = [], []

    def say(s=""):
        print(s, flush=True)
        log.append(s)

    say("# Morning pipeline, step 1: does a free 500-stock ranking's top 10 beat SPY?")
    say(f"Stocks: {len(m.syms)} (today's S&P 500 + Nasdaq-100). Tuning {m.dates[ds]}..{m.dates[de]}, "
        f"holdout {m.dates[hs]}..{m.dates[he]}, headlines {m.dates[ns]}..{m.dates[-1]}.")
    say("Buy at the next open, sell at the close (next day) or 5 sessions later (next week); 5 bp slippage a side.")
    windows = [("tuning", ds, de), ("holdout", hs, he), ("news months", ns, he)]
    n_tried = 0
    for kind in MS.SCORES:
        sc = MS.score_matrix(m, kind, cnt)
        ev = MS.top_n_events(m, sc, 10, setup=kind)
        say(f"\n## {kind}")
        for hname, (h, rules) in HOLDS.items():
            for wname, a, b in windows:
                if kind.startswith("news") and wname != "news months":
                    continue
                if not kind.startswith("news") and wname == "news months" and kind not in ("composite", "momentum"):
                    continue
                n_tried += 1
                fs = MS.forward_stats(m, ev, h, a, b)
                r = simulate(m, ev, rules, a, b, name=f"{kind} top10 {hname}")
                luck = luck_check(m, ev, rules, a, b, seeds=20)
                say(f"{hname:<9} {wname:<11} list: picks {fs['pick_pct']:+.3f}%/trade vs SPY {fs['spy_pct']:+.3f}% "
                    f"(diff {fs['vs_spy_pct']:+.3f}%, t {fs['vs_spy_t']:+.1f}; beat SPY {fs['beat_spy_days']:.0f}% of days) "
                    f"vs avg stock {fs['vs_avg_pct']:+.3f}% (t {fs['vs_avg_t']:+.1f})")
                say(f"{'':<21} $12k account: ${r.final_equity:,.0f} vs SPY ${r.spy_equity:,.0f}, DD {r.max_dd_pct:.1f}% "
                    f"(SPY {r.spy_max_dd_pct:.1f}%), {r.trades} trades, beat {luck['beat_share'] * 100:.0f}% of random twins"
                    f" -> {'PASS' if r.passed else 'fail: ' + '; '.join(r.why)}")
                rows.append({"score": kind, "hold": hname, "window": wname, **fs,
                             "final": r.final_equity, "spy": r.spy_equity, "dd": r.max_dd_pct, "trades": r.trades,
                             "twins": luck["beat_share"], "passed": r.passed, "why": r.why})
    say(f"\n{n_tried} checks; luck bar for t: {math.sqrt(2 * math.log(n_tried)):.2f}")
    with open(os.path.join(out, "rows.json"), "w") as fh:
        json.dump(rows, fh, indent=1, default=float)
    with open(os.path.join(out, "log.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f}s")
