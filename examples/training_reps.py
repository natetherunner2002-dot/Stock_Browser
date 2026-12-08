"""Training reps: run Patrick through many different past trades, leak-free, and learn from his mistakes.

Each setup family (gap-and-go, dip buying, breakouts, momentum, earnings moves, random stocks) supplies
past trade ideas decided AFTER Patrick's training cutoff (default 2026-07-01). Patrick judges each as it
looked at the decision close (prices + headlines published before the close; leak audit before every paid
call). The outcome is the hold-period return after costs, and vs the average stock.

    python3 examples/training_reps.py runs/bars.json.gz --news runs/news.json.gz --per-setup 40 \
        --patrick claude --allow-spend --claude-limit 7 --prior runs/rule_vs_agents.json --out runs/reps.json

Rows from earlier runs (--prior) are reused, never paid for twice. examples/training_lessons.py turns the
rows into lessons and checks them on later days.
"""
import argparse
import gzip
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from examples.hard_case import leak_audit  # noqa: E402
from examples.patrick_sample import lets_through  # noqa: E402
from predictors import signals as S  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BULL, DebateAgent, StatsAgent  # noqa: E402
from predictors.market_data import MarketDataError, alpaca_cases  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.round import public_view  # noqa: E402
from predictors.signal_lab import Event, Market  # noqa: E402

COST_PCT = 0.10

SETUPS = {
    # name: (hold, describe(features) -> why text)
    "gap_and_go": (10, lambda x: f"gap-and-go: opened {x['gap']:+.1f}% above yesterday's close on {x['vol']:.1f}x "
                                 f"normal volume and held the gap into the close"),
    "dip": (5, lambda x: f"dip buy: down {x['r5']:+.1f}% over the last 5 days, among the biggest 5-day losers in the "
                         f"index; short-term losers often bounce"),
    "breakout": (10, lambda x: f"breakout: closed at a new 52-week high on {x['vol']:.1f}x normal volume, above its "
                               f"50-day average"),
    "momentum": (10, lambda x: f"momentum: one of the index's strongest stocks over the past year "
                               f"({x['mom']:+.0f}% skipping the last month)"),
    "earnings_move": (10, lambda x: f"post-earnings move: moved {x['abn']:+.1f} volatilities vs the market on its "
                                    f"earnings reaction day and closed near the day's high"),
    "random": (10, lambda x: "a randomly chosen index stock (control group): judge it on its own merits"),
    # shorts: the trade makes money if the stock falls
    "short_gap_down": (2, lambda x: f"short the gap-down: opened {x['gap']:+.1f}% below yesterday's close on "
                                    f"{x['vol']:.1f}x normal volume and stayed down into the close"),
    "short_breakdown": (3, lambda x: f"short the breakdown: closed at a new 52-week low on {x['vol']:.1f}x normal "
                                     f"volume, below its 50-day average"),
    "short_fade_runup": (3, lambda x: f"short the run-up: up {x['r5']:+.1f}% in 5 days, among the index's biggest "
                                      f"5-day gainers; big run-ups often pull back"),
    "short_momentum_losers": (1, lambda x: f"short a laggard: one of the index's weakest stocks over the past year "
                                           f"({x['mom']:+.0f}% skipping the last month)"),
}
SHORTS = {k for k in SETUPS if k.startswith("short_")}


def setup_events(m, name, rng):
    f = S._features(m)
    if name == "gap_and_go":
        return S.gap_go(m, regime=None)
    if name == "dip":
        return S.reversal(m, regime=None)
    if name == "breakout":
        return S.breakout(m, regime=None)
    if name == "momentum":
        return S.momentum(m, top=10, every=5, regime=None)
    if name == "earnings_move":
        return [e for e in S.earnings_drift(m, side="long")]
    if name == "short_gap_down":
        return S.gap_down(m)
    if name == "short_breakdown":
        return S.breakdown(m)
    if name == "short_fade_runup":
        return S.fade_runup(m)
    if name == "short_momentum_losers":
        return S.momentum_losers(m, every=1)
    if name == "random":
        out = []
        for t in range(260, len(m.dates)):
            ok = np.nonzero(np.nan_to_num(f["advol20"][:, t]) >= 20e6)[0]
            if len(ok):
                out.append(Event(t, int(rng.choice(ok)), +1, 0.0))
        return out
    raise ValueError(name)


def trade_row(m, e, name, hold):
    f = S._features(m)
    s, t = e.sym, e.t
    entry, exit_ = m.O[s, t + 1], m.C[s, t + hold]
    with np.errstate(all="ignore"):
        avg = float(np.nanmean(m.C[:, t + hold] / m.O[:, t + 1] - 1)) * 100
    side = -1 if name in SHORTS else 1
    net = side * (exit_ / entry - 1) * 100 - COST_PCT - (hold / 252 if side < 0 else 0)  # 1%/yr borrow on shorts
    if not np.isfinite(net):
        return None
    x = {"gap": float(f["gap"][s, t]) * 100, "vol": float(f["vratio"][s, t]), "r5": float(f["r5"][s, t]) * 100,
         "mom": float(f["mom12_1"][s, t]) * 100, "abn": float(f["abn1"][s, t])}
    return {"setup": name, "symbol": m.syms[s], "decided": m.dates[t], "hold": hold, "side": "SELL" if side < 0 else "BUY",
            "net_pct": round(float(net), 3), "excess_pct": round(float(net - side * avg), 3), "why": SETUPS[name][1](x)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bars")
    ap.add_argument("--news", help="news.json.gz (earnings reaction days for the earnings_move setup)")
    ap.add_argument("--setups", default=",".join(SETUPS))
    ap.add_argument("--per-setup", type=int, default=40)
    ap.add_argument("--after", default="2026-07-01")
    ap.add_argument("--before", default="9999-12-31", help="only ideas decided on/before this day")
    ap.add_argument("--hold", type=int, help="hold every idea this many sessions instead of the setup's own")
    ap.add_argument("--tag", default="", help="label kept on each row, e.g. practice-week-2026-11-30")
    ap.add_argument("--seed", type=int, default=21)
    ap.add_argument("--patrick", choices=["mock", "claude"], default="mock")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--claude-limit", type=float, default=7.00)
    ap.add_argument("--effort", default="high")
    ap.add_argument("--feed", default="iex")
    ap.add_argument("--prior", action="append", default=[], help="earlier results to reuse (rows)")
    ap.add_argument("--out", default="runs/reps.json")
    a = ap.parse_args(argv)
    rng = random.Random(a.seed)
    m = Market.load(a.bars)
    if a.news and Path(a.news).exists():
        with gzip.open(a.news, "rt") as fh:
            S.use_news_earnings(m, json.load(fh)["news"])
    rows, seen = [], set()
    for p in a.prior:
        if Path(p).exists():
            for r in json.loads(Path(p).read_text()).get("rows", []):
                r.setdefault("setup", "gap_and_go")
                r.setdefault("hold", 10)
                if r.get("patrick", a.patrick) == a.patrick or "patrick" not in r:
                    key = (r["setup"], r["symbol"], r["decided"])
                    if key not in seen:
                        seen.add(key)
                        rows.append(r)
    print(f"{len(rows)} rows reused from earlier runs")
    claude = None
    if a.patrick == "claude":
        claude = ClaudeProvider(effort=a.effort, allow_spend=a.allow_spend, max_tokens=5000,
                                cap=SpendCap(run_limit=a.claude_limit, total_limit=a.claude_limit,
                                             log_path="runs/reps_spend.jsonl"))
    patrick = DebateAgent(BULL, claude or get_provider("mock"))
    clayton = StatsAgent()
    stop = False
    for name in a.setups.split(","):
        hold = a.hold or SETUPS[name][0]
        have = sum(1 for r in rows if r["setup"] == name and a.after <= r["decided"] <= a.before)
        pool = [e for e in setup_events(m, name, np.random.default_rng(a.seed))
                if a.after <= m.dates[e.t] <= a.before and e.t + hold < len(m.dates)]
        pool = [e for e in pool if (name, m.syms[e.sym], m.dates[e.t]) not in seen]
        need = max(0, a.per_setup - have)
        pick = sorted(rng.sample(pool, min(need, len(pool))), key=lambda e: e.t)
        print(f"{name}: {len(pool)} ideas after {a.after}, {have} already judged, judging {len(pick)}", flush=True)
        for e in pick:
            t = trade_row(m, e, name, hold)
            if not t:
                continue
            try:
                case = alpaca_cases([t["symbol"]], news=True, feed=a.feed, decide_on=t["decided"])[0]
            except (MarketDataError, IndexError) as err:
                print(f"  {t['symbol']} {t['decided']}: no case ({err})")
                continue
            problems, _ = leak_audit(case)
            if problems:
                print(f"  {t['symbol']} {t['decided']}: leak audit failed, skipped")
                continue
            pub = public_view(case)
            pub["horizon"] = f"close of the {hold}th trading day"
            stats = clayton.predict(pub)
            proposal = {"symbol": t["symbol"], "side": t["side"], "qty": 1, "entry_usd": pub["prior_closes_usd"][-1],
                        "horizon": pub["horizon"], "stop_loss_pct": 5.0,
                        "why": t["why"] + (". Judge whether THIS idea is likely to beat the market over the hold."
                                           if t["side"] == "BUY" else
                                           ". A short makes money only if the stock falls; losses grow if it rises."
                                           " Judge whether THIS short is likely to make money over the hold.")}
            try:
                arg = patrick.argue(pub, proposal, stats)
            except (SpendCapError, ClaudeError) as err:
                print(f"Stopped: {err}")
                stop = True
                break
            want = "up" if t["side"] == "BUY" else "down"
            row = {**t, "tag": a.tag, "patrick": a.patrick,
                   "clayton_agrees": stats.get("direction") == want and stats.get("action") not in (None, "abstain"), "headlines": len(case["research"]), "confidence": arg["confidence"],
                   "worth_voting": arg["worth_voting"], "probability": arg["probability"],
                   "through": lets_through(arg), "summary": arg["summary"],
                   "review": arg.get("risks") or arg.get("assumptions")}
            rows.append(row)
            seen.add((name, t["symbol"], t["decided"]))
            print(f"  {name:21} {t['side']:4} {t['decided']} {t['symbol']:5} {t['net_pct']:+6.2f}% (vs avg {t['excess_pct']:+6.2f}%)  "
                  f"Patrick {'YES' if row['through'] else 'no '} p={arg['probability']:.2f}", flush=True)
        if stop:
            break
    res = {"after": a.after, "patrick": a.patrick, "n": len(rows),
           "cost_usd": round(claude.cap.run_spent, 4) if claude else 0.0, "rows": rows}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1, default=str))
    print(f"{len(rows)} rows, this run cost ${res['cost_usd']:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
