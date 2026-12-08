"""Backtest the agents' free decision rules on years of real daily bars and compare with SPY. Free, offline.

    python3 examples/backtest.py runs/bars.json.gz --out runs/backtest

Writes <out>/report.md (plain-English results, the real-money bar, mistakes and lessons),
<out>/summary.json, <out>/trades.jsonl, <out>/equity.csv and <out>/backtest_lessons.json.
See predictors/backtest.py for exactly what is replayed and what is not.
"""
import argparse
import json
import os
import sys
import time
from dataclasses import replace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from predictors import backtest as bt  # noqa: E402


def money(x):
    return f"${x:,.0f}"


def variants(base):
    """The main run plus the checks that show how fragile the result is."""
    return [
        replace(base, label="Main: Clayton's calls, both sides, 5 bp slippage"),
        replace(base, sides="long", label="Long only (shorts are not approved yet)"),
        replace(base, learn=True, label="Main + lessons loop (learns 'avoid' rules from its own earlier losses)"),
        replace(base, sides="long", learn=True, label="Long only + lessons loop"),
        replace(base, slippage_bps=0.0, label="Main with zero slippage (best case)"),
        replace(base, slippage_bps=15.0, label="Main with 15 bp slippage (worse fills)"),
        replace(base, top_n=1, label="Main, only the single strongest call a day"),
    ]


def report(results, meta, s):
    main = results[0]["summary"]
    lines = [f"# Backtest: Nate's agents on {meta['years']} years of real prices", "",
             f"Data: {meta['stocks']} stocks (S&P 500 + Nasdaq-100, {meta['feed']} feed, fetched {meta['fetched']}), "
             f"test window {main['from']} to {main['to']} ({main['days']} trading days). Start {money(s.start_usd)}.", "",
             "## The answer", ""]
    for r in results:
        sm = r["summary"]
        lines.append(f"- **{sm['label']}**: {sm['trades']} trades, {money(sm['end_usd'])} at the end "
                     f"({sm['return_pct']:+.1f}%) vs SPY {money(sm['spy_end_usd'])} ({sm['spy_return_pct']:+.1f}%); "
                     f"max drawdown {sm['max_drawdown_pct']:.1f}% (SPY {sm['spy_max_drawdown_pct']:.1f}%); "
                     f"avg trade {sm['avg_net_pct']:+.3f}% after costs, win rate {(sm['win_rate'] or 0):.0%}. "
                     f"Real-money bar: **{'PASSED' if sm['bar']['passed'] else 'not passed'}**.")
    lines += ["", "## Real-money bar (main run)", ""]
    for text, ok in main["bar"]["checks"]:
        lines.append(f"- {'PASS' if ok else 'FAIL'}: {text}")
    lines += ["", "## Main run by year", "", "| Year | Trades | Avg trade | Agents | SPY |", "|---|---|---|---|---|"]
    for y, v in main["by_year"].items():
        lines.append(f"| {y} | {v['trades']} | {v['avg_net_pct']:+.3f}% | {v['agents_pct']:+.1f}% | {v['spy_pct']:+.1f}% |")
    lines += ["", f"By side: " + "; ".join(f"{k} {v['trades']} trades, avg {v['avg_net_pct']:+.3f}%, win {v['win_rate']:.0%}"
                                          for k, v in main["by_side"].items()),
              f"Stops hit: {main['stops']}. AI bill over the test: {money(main['ai_cost_usd'])}. "
              f"Sharpe {main['sharpe']:.2f} (SPY {main['spy_sharpe']:.2f}). Average trade t-statistic {main['t_stat']:.2f} "
              "(about 2 or more would mean the edge is unlikely to be luck).", "",
              "## Mistakes: what the losing trades had in common (main run)", "",
              "| Pattern | Trades | Avg after costs | Win rate | t |", "|---|---|---|---|---|"]
    for p in results[0]["mistakes"]["patterns"]:
        lines.append(f"| {p['pattern']} | {p['trades']} | {p['avg_net_pct']:+.3f}% | {p['win_rate']:.0%} | {p['t']:.1f} |")
    lines += ["", "Worst trades:", ""]
    for t in results[0]["mistakes"]["worst"][:8]:
        c = t["context"]
        lines.append(f"- {t['exit_date']} {t['side']} {t['symbol']}: {t['net_pct']:+.2f}% ({t['exit']}), opened "
                     f"{c['gap_with_pct']:+.2f}% in our favour, 5-day move {c['move5_with_pct']:+.1f}% our way")
    learn = next((r for r in results if r["settings"]["learn"]), None)
    if learn:
        lines += ["", "## Lessons loop (walk-forward: each quarter only uses trades that had already closed)", ""]
        for q, keys in learn["lessons_by_quarter"].items():
            lines.append(f"- {q}: {', '.join(keys) or 'no lessons yet'}")
        lines += ["", "Lessons it would carry forward now:", ""]
        for k, v in learn["lessons_now"].items():
            lines.append(f"- {v['text']}")
        if not learn["lessons_now"]:
            lines.append("- none clear enough (needs 30+ trades, t <= -1.5, losing in both halves)")
    lines += ["", "## Walk-forward fits of Clayton (main run)", ""]
    for d, m in results[0]["models"].items():
        lines.append(f"- from {d}: trained on {m['from']}..{m['to']} ({m['n']} samples), shrink {m['k']:g}, "
                     f"call threshold {m['z_call']:g}")
    lines += ["", "## What this does and does not test", "",
              "- Replayed: Clayton (re-fitted each quarter on past data only), the scan, Taylor's side and stop rules, "
              "fills at the next open, exit at the close, slippage, fees, and the AI bill per day.",
              "- Not replayed: Patrick, Matthew and Cameron (paid language models). They also know what happened on "
              "most of these days from their training, so replaying them here would leak the answers.",
              "- Live, the bull/bear gate blocks trades when there is no news, so the live system trades far less "
              "often than this replay. This measures the edge of the price signal the council is voting on.",
              "- The stock list is today's index members, which flatters buys (companies that fell out are missing).",
              "- Each trade uses a third of the account (no leverage). Under $25k, US pattern-day-trader rules allow "
              "only 3 day trades per 5 business days in a margin account; a cash account avoids that but can only "
              "reuse settled cash (T+1).", ""]
    return "\n".join(lines)


def agent_lessons(sm, learned):
    """What the live agents should carry from the backtest (read by predictors/lessons.backtest_block).
    Patrick and Clayton are Nate's agents, so these are fed to them; Drew's agents are not changed."""
    span = f"{sm['from'][:7]} to {sm['to'][:7]}"
    if sm["avg_net_pct"] < 0:
        patrick = (f"Backtest {span}: {sm['trades']} trades taken on Clayton's buy/sell call alone averaged "
                   f"{sm['avg_net_pct']:+.2f}% each after costs (win rate {sm['win_rate']:.0%}; account "
                   f"{sm['return_pct']:+.0f}% vs SPY {sm['spy_return_pct']:+.0f}%). A stats call is not a reason to "
                   "trade by itself: argue from independent, confirmed facts, and give low odds when the stats are "
                   "all there is.")
        clayton = (f"Backtest {span}: walk-forward calls averaged {sm['avg_net_pct']:+.2f}% a trade after costs "
                   f"over {sm['trades']} trades (t {sm['t_stat']:+.1f}); treat a call as weak evidence.")
    else:
        patrick = (f"Backtest {span}: {sm['trades']} trades on Clayton's calls averaged {sm['avg_net_pct']:+.2f}% "
                   f"each after costs (win rate {sm['win_rate']:.0%}). Stats calls carried some edge; still check the news.")
        clayton = (f"Backtest {span}: walk-forward calls averaged {sm['avg_net_pct']:+.2f}% a trade after costs "
                   f"over {sm['trades']} trades (t {sm['t_stat']:+.1f}).")
    out = {"Patrick": [patrick], "Clayton": [clayton]}
    out["Patrick"] += [v["text"] for v in learned.values()][:1]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bars")
    ap.add_argument("--out", default="runs/backtest")
    ap.add_argument("--start-usd", type=float, default=12000.0)
    ap.add_argument("--ai-cost-per-day", type=float, default=0.50)
    ap.add_argument("--test-from", default=None, help="first decision day (default: once a year of samples exists)")
    ap.add_argument("--only-main", action="store_true")
    ap.add_argument("--workers", type=int, default=None)
    a = ap.parse_args(argv)
    t0 = time.time()
    bars, feed, fetched = bt.load_bars(a.bars)
    rows = bt.build_rows(bars, workers=a.workers)
    print(f"{len(rows)} stock-days from {len(bars) - 1} stocks in {time.time() - t0:.0f}s")
    base = bt.Settings(start_usd=a.start_usd, ai_cost_per_day_usd=a.ai_cost_per_day)
    runs, models = [], {}
    for s in (variants(base)[:1] if a.only_main else variants(base)):
        print(f"- {s.label}")
        res = bt.run(rows, bars[bt.BENCH], s, test_from=a.test_from, models=models)
        res["summary"] = bt.summarize(res, s)
        res["mistakes"] = bt.mistakes(res["trades"])
        sm = res["summary"]
        print(f"  {sm['trades']} trades, end {money(sm['end_usd'])} vs SPY {money(sm['spy_end_usd'])}, "
              f"DD {sm['max_drawdown_pct']:.1f}%, avg {sm['avg_net_pct']:+.3f}%, bar {'PASS' if sm['bar']['passed'] else 'fail'}")
        runs.append(res)
    years = runs[0]["summary"]["years"]
    meta = {"stocks": len(bars) - 1, "feed": feed, "fetched": (fetched or "")[:10], "years": f"{years:.1f}"}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(report(runs, meta, base))
    with open(os.path.join(a.out, "summary.json"), "w") as f:
        json.dump({"meta": meta, "runs": [{"summary": r["summary"], "settings": r["settings"], "models": r["models"],
                                           "lessons_by_quarter": r["lessons_by_quarter"], "lessons_now": r["lessons_now"],
                                           "patterns": r["mistakes"]["patterns"]} for r in runs]}, f, indent=1)
    with open(os.path.join(a.out, "trades.jsonl"), "w") as f:
        for t in runs[0]["trades"]:
            f.write(json.dumps(t) + "\n")
    with open(os.path.join(a.out, "equity.csv"), "w") as f:
        f.write("date,agents_usd,spy_usd,trades\n")
        for c in runs[0]["curve"]:
            f.write(f"{c['date']},{c['equity']},{c['spy']},{c['trades']}\n")
    learn = next((r for r in runs if r["settings"]["learn"]), runs[0])
    with open(os.path.join(a.out, "backtest_lessons.json"), "w") as f:
        json.dump({"source": "backtest", "window": [runs[0]["summary"]["from"], runs[0]["summary"]["to"]],
                   "agents": agent_lessons(runs[0]["summary"], learn["lessons_now"]),
                   "lessons": learn["lessons_now"], "patterns": learn["mistakes"]["patterns"]}, f, indent=1)
    print(f"Done in {time.time() - t0:.0f}s -> {a.out}/report.md")


if __name__ == "__main__":
    main()
