"""Live training reps: each trading day after the close, today's real setups get judged by Patrick and are
scored when their hold ends. No orders. Paid, small and capped (default $0.25 a day).

    python3 examples/live_reps.py runs/bars.json.gz --store runs/live --patrick claude --allow-spend

1. settle: every pending idea whose hold has ended gets its result (after costs, and vs the average stock)
   and moves to settled.jsonl, in the same row format as the past-trade reps (source "live")
2. judge:  today's ideas from each setup (gap-and-go first, at most --max-ideas), judged as of today's close
           with today's headlines, saved to pending.jsonl
examples/training_lessons.py reads settled.jsonl together with the past-trade reps.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from examples.patrick_sample import lets_through  # noqa: E402
from examples.training_reps import SETUPS, setup_events, trade_row  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BULL, DebateAgent, StatsAgent  # noqa: E402
from predictors.market_data import MarketDataError, alpaca_cases  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.round import public_view  # noqa: E402
from predictors.signal_lab import Market  # noqa: E402

ORDER = ["gap_and_go", "short_gap_down", "earnings_move", "short_breakdown", "breakout", "dip",
         "short_momentum_losers", "short_fade_runup", "momentum", "random"]


def read_jsonl(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()] if Path(p).exists() else []


def settle(m, store):
    pending, done, still = read_jsonl(store / "pending.jsonl"), [], []
    for r in pending:
        t = m.ix.get(r["decided"])
        if t is None or t + r["hold"] >= len(m.dates):
            still.append(r)
            continue
        s = m.si.get(r["symbol"])
        entry, exit_ = m.O[s, t + 1], m.C[s, t + r["hold"]]
        with np.errstate(all="ignore"):
            avg = float(np.nanmean(m.C[:, t + r["hold"]] / m.O[:, t + 1] - 1)) * 100
        sd = -1 if r.get("side") == "SELL" else 1
        net = sd * (exit_ / entry - 1) * 100 - 0.10 - (r["hold"] / 252 if sd < 0 else 0)
        if not np.isfinite(net):
            continue
        done.append({**r, "net_pct": round(float(net), 3), "excess_pct": round(float(net - sd * avg), 3),
                     "settled_on": m.dates[t + r["hold"]]})
    with open(store / "settled.jsonl", "a") as f:
        for r in done:
            f.write(json.dumps(r) + "\n")
    (store / "pending.jsonl").write_text("".join(json.dumps(r) + "\n" for r in still))
    return done, still


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bars")
    ap.add_argument("--store", default="runs/live")
    ap.add_argument("--max-ideas", type=int, default=8)
    ap.add_argument("--patrick", choices=["mock", "claude"], default="mock")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--claude-limit", type=float, default=0.25)
    ap.add_argument("--month-limit", type=float, default=6.00)
    ap.add_argument("--feed", default="sip")
    a = ap.parse_args(argv)
    store = Path(a.store)
    store.mkdir(parents=True, exist_ok=True)
    m = Market.load(a.bars)
    today = m.dates[-1]
    done, still = settle(m, store)
    print(f"settled {len(done)} idea(s); {len(still)} still running")
    if any(r["decided"] == today for r in still) or any(r["decided"] == today for r in read_jsonl(store / "settled.jsonl")):
        print(f"{today} already judged")
        return 0
    t = len(m.dates) - 1
    ideas, rng = [], np.random.default_rng(int(today.replace("-", "")))
    for name in ORDER:
        evs = sorted((e for e in setup_events(m, name, rng) if e.t == t), key=lambda e: -e.score)
        for e in evs[:1]:
            ideas.append((name, e))
    ideas = ideas[:a.max_ideas]
    print(f"{today}: {len(ideas)} idea(s): " + ", ".join(f"{n} {m.syms[e.sym]}" for n, e in ideas))
    claude = None
    if a.patrick == "claude":
        claude = ClaudeProvider(effort="high", allow_spend=a.allow_spend, max_tokens=5000,
                                cap=SpendCap(run_limit=a.claude_limit, total_limit=a.month_limit,
                                             log_path=str(store / f"spend-{today[:7]}.jsonl")))
    patrick = DebateAgent(BULL, claude or get_provider("mock"))
    clayton = StatsAgent()
    new = []
    for name, e in ideas:
        hold = SETUPS[name][0]
        f_row = {"setup": name, "symbol": m.syms[e.sym], "decided": today, "hold": hold}
        why = SETUPS[name][1]({"gap": float(np.nan_to_num(m.O[e.sym, t] / m.C[e.sym, t - 1] - 1)) * 100,
                               "vol": float(np.nan_to_num(m.V[e.sym, t] / np.nanmean(m.V[e.sym, t - 20:t]))),
                               "r5": float(np.nan_to_num(m.C[e.sym, t] / m.C[e.sym, t - 5] - 1)) * 100,
                               "mom": float(np.nan_to_num(m.C[e.sym, t - 21] / m.C[e.sym, t - 252] - 1)) * 100,
                               "abn": float(e.score)})
        try:
            case = alpaca_cases([f_row["symbol"]], mode="live", news=True, feed=a.feed)[0]
        except (MarketDataError, IndexError) as err:
            print(f"  {f_row['symbol']}: no case ({err})")
            continue
        if case.get("as_of") and case["as_of"] != today:
            print(f"  {f_row['symbol']}: case is for {case['as_of']}, not {today}; skipped")
            continue
        pub = public_view(case)
        pub["horizon"] = f"close of the {hold}th trading day"
        stats = clayton.predict(pub)
        side = "SELL" if name.startswith("short_") else "BUY"
        f_row["side"] = side
        proposal = {"symbol": f_row["symbol"], "side": side, "qty": 1, "entry_usd": pub["prior_closes_usd"][-1],
                    "horizon": pub["horizon"], "stop_loss_pct": 5.0,
                    "why": why + (". Judge whether THIS idea is likely to beat the market over the hold." if side == "BUY"
                                  else ". A short makes money only if the stock falls. Judge whether THIS short is "
                                       "likely to make money over the hold.")}
        try:
            arg = patrick.argue(pub, proposal, stats)
        except (SpendCapError, ClaudeError) as err:
            print(f"Stopped: {err}")
            break
        row = {**f_row, "source": "live", "why": why, "patrick": a.patrick, "headlines": len(case["research"]),
               "confidence": arg["confidence"], "worth_voting": arg["worth_voting"],
               "probability": arg["probability"], "through": lets_through(arg), "summary": arg["summary"]}
        new.append(row)
        print(f"  {name:13} {row['symbol']:5} Patrick {'YES' if row['through'] else 'no '} p={arg['probability']:.2f}")
    with open(store / "pending.jsonl", "a") as fh:
        for r in new:
            fh.write(json.dumps(r) + "\n")
    print(f"judged {len(new)}; cost ${claude.cap.run_spent if claude else 0:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
