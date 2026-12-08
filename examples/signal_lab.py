"""Signal lab report: score every registered candidate signal on the DEV years and, once, on the HOLDOUT,
against SPY and against random twins, after costs. Free, offline.

    python3 examples/signal_lab.py --bars runs/bars.json.gz [--news runs/news.json.gz] --out runs/lab

Writes report.md (plain-English table + the bar) and results.json.
"""
import argparse
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors.signal_lab import BAR, Market, Rules, luck_check, periods, simulate, to_json  # noqa: E402
from predictors.signals import candidates  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bars", required=True)
    ap.add_argument("--news", help="news.json.gz from fetch_events.py (adds the earnings and news signals)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, default=20, help="random twins per window")
    a = ap.parse_args(argv)
    m = Market.load(a.bars)
    news = None
    if a.news and os.path.exists(a.news):
        with gzip.open(a.news, "rt") as f:
            news = json.load(f)["news"]
    rows, lines = [], []
    for name, family, events, rk, first in candidates(m, news):
        rules = Rules(**rk)
        ds, de, hs, he = periods(m, first_day=first)
        dev = simulate(m, events, rules, ds, de, name=name)
        dl = luck_check(m, events, rules, ds, de, seeds=a.seeds)
        hold = simulate(m, events, rules, hs, he, name=name)
        hl = luck_check(m, events, rules, hs, he, seeds=a.seeds)
        live_ok = dev.passed and hold.passed and dl["beat_share"] >= 0.9 and hl["beat_share"] >= 0.9
        rows.append({"name": name, "family": family, "rules": rk, "dev": to_json(dev), "dev_luck": dl,
                     "holdout": to_json(hold), "holdout_luck": hl, "passes_bar": live_ok})
        for lab, r, l in (("dev", dev, dl), ("holdout", hold, hl)):
            print(f"{lab:<8}{r.line()} | beat {l['beat_share'] * 100:.0f}% of random twins", flush=True)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(rows, f, indent=1, default=float)
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(report(rows, m, news))
    print(open(os.path.join(a.out, "report.md")).read())


def report(rows, m, news):
    out = ["# Signal lab", "",
           f"Bars {m.dates[0]}..{m.dates[-1]}, {len(m.syms)} stocks (today's S&P 500 + Nasdaq-100)."
           + (f" Headlines {news[0][0][:10]}..{news[-1][0][:10]} ({len(news):,})." if news else " No headlines."),
           "", f"**The bar:** beat SPY after all costs, {BAR['min_trades']}+ trades, drawdown under "
           f"{BAR['max_drawdown_pct']:.0f}%, on the tuning years AND the holdout, and beat 90% of random twins "
           "(same days, random stocks) in both. $12,000, 5 bp slippage a side, fees.", "",
           "| Signal | Window | Trades | Avg trade | vs avg stock | $12k became | SPY | Drawdown | Beat twins | Verdict |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        for lab, k, lk in (("tuning", "dev", "dev_luck"), ("holdout", "holdout", "holdout_luck")):
            x, l = r[k], r[lk]
            verdict = ("PASS" if r["passes_bar"] else "fail") if lab == "holdout" else ("ok" if x["passed"] else "; ".join(x["why"]))
            if lab == "holdout" and not r["passes_bar"]:
                verdict = "fail: " + ("; ".join(x["why"]) or "tuning years or twins")
            out.append(f"| {r['name'] if lab == 'tuning' else ''} | {lab} {x['start']}..{x['end']} | {x['trades']} | "
                       f"{x['avg_net_pct']:+.2f}% | {x['excess_pct_avg']:+.2f}% (t {x['excess_t']:+.1f}) | "
                       f"${x['final_equity']:,.0f} | ${x['spy_equity']:,.0f} | {x['max_dd_pct']:.1f}% | "
                       f"{l['beat_share'] * 100:.0f}% | {verdict} |")
    out += ["", "Caveats: the stock list is today's index members, which flatters buying (the random twins and "
            "the 'vs avg stock' column correct for most of that); shorts assume free borrowing; headline-based "
            "signals only have the years the headlines cover."]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    main()
