"""Rule + intuition: does Patrick's judgment improve the gap-and-go rule? Paid, capped.

The signal lab found one rule with a real edge over random picks (gap-and-go: a 4%+ gap up held into the
close on 2.5x+ volume, held 10 sessions), though not enough to beat SPY. Here the rule finds the
candidates and Patrick (Claude) judges each one as it looked at the decision close: prices plus Dillon's
Alpaca headlines published before the close (leak audit before every paid call). Only days AFTER
Patrick's training cutoff are used (default 2026-07-01), so he cannot remember what happened.

Then: rule alone vs rule + Patrick's veto, same 10-session trades after costs, and vs the average stock.

    python3 examples/rule_vs_agents.py runs/bars.json.gz --n 60 --patrick claude --allow-spend --claude-limit 3
    python3 examples/rule_vs_agents.py runs/bars.json.gz --n 3            # free: mock Patrick
"""
import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from examples.hard_case import leak_audit  # noqa: E402
from examples.patrick_sample import compare, lets_through  # noqa: E402
from predictors import signals as S  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BULL, DebateAgent, StatsAgent  # noqa: E402
from predictors.market_data import MarketDataError, alpaca_cases  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.round import public_view  # noqa: E402
from predictors.signal_lab import Market  # noqa: E402

HOLD = 10
COST_PCT = 0.10  # 5 bp slippage each way


def candidates(m, after, hold=HOLD):
    """Gap-and-go trades decided on/after `after` whose 10-session exit is already known."""
    f = S._features(m)
    out = []
    for e in S.gap_go(m, regime=None):
        day = m.dates[e.t]
        if day < after or e.t + hold >= len(m.dates):
            continue
        s, t = e.sym, e.t
        entry, exit_ = m.O[s, t + 1], m.C[s, t + hold]
        with np.errstate(all="ignore"):
            avg = float(np.nanmean(m.C[:, t + hold] / m.O[:, t + 1] - 1)) * 100
        net = (exit_ / entry - 1) * 100 - COST_PCT
        out.append({"symbol": m.syms[s], "decided": day, "net_pct": round(float(net), 3),
                    "excess_pct": round(float(net - avg), 3), "gap_pct": round(float(f["gap"][s, t]) * 100, 2),
                    "volume_x": round(float(f["vratio"][s, t]), 1),
                    "mom12_pos": bool(f["mom12_1"][s, t] > 0)})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bars")
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--after", default="2026-07-01")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--patrick", choices=["mock", "claude"], default="mock")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--claude-limit", type=float, default=3.00)
    ap.add_argument("--effort", default="high")
    ap.add_argument("--feed", default="iex")
    ap.add_argument("--out", default="runs/rule_vs_agents.json")
    a = ap.parse_args(argv)
    m = Market.load(a.bars)
    pool = candidates(m, a.after)
    sample = sorted(random.Random(a.seed).sample(pool, min(a.n, len(pool))), key=lambda t: t["decided"])
    print(f"{len(pool)} gap-and-go trades decided on/after {a.after}; judging {len(sample)}")
    claude = None
    if a.patrick == "claude":
        claude = ClaudeProvider(effort=a.effort, allow_spend=a.allow_spend, max_tokens=5000,
                                cap=SpendCap(run_limit=a.claude_limit, total_limit=a.claude_limit,
                                             log_path="runs/rule_vs_agents_spend.jsonl"))
    patrick = DebateAgent(BULL, claude or get_provider("mock"))
    clayton = StatsAgent()
    rows = []
    for t in sample:
        try:
            case = alpaca_cases([t["symbol"]], news=True, feed=a.feed, decide_on=t["decided"])[0]
        except (MarketDataError, IndexError) as e:
            print(f"  {t['symbol']} {t['decided']}: no case ({e})")
            continue
        problems, _ = leak_audit(case)
        if problems:
            print(f"  {t['symbol']} {t['decided']}: leak audit failed, skipped: {'; '.join(problems)}")
            continue
        pub = public_view(case)
        pub["horizon"] = f"close of the {HOLD}th trading day"
        stats = clayton.predict(pub)
        proposal = {"symbol": t["symbol"], "side": "BUY", "qty": 1, "entry_usd": pub["prior_closes_usd"][-1],
                    "horizon": pub["horizon"], "stop_loss_pct": 5.0,
                    "why": (f"gap-and-go setup: opened {t['gap_pct']:+.1f}% above yesterday's close on "
                            f"{t['volume_x']:.1f}x normal volume and held the gap into the close. In the lab this "
                            f"setup beat the average stock by about 1% per 10-day hold, but not every one works: "
                            f"judge whether THIS gap has a real reason to keep going (news, earnings, guidance) "
                            f"or is likely to fade.")}
        try:
            arg = patrick.argue(pub, proposal, stats)
        except (SpendCapError, ClaudeError) as e:
            print(f"Stopped: {e}")
            break
        row = {**t, "side": "BUY", "headlines": len(case["research"]), "confidence": arg["confidence"],
               "worth_voting": arg["worth_voting"], "probability": arg["probability"],
               "through": lets_through(arg), "clayton_call": stats.get("call"), "summary": arg["summary"]}
        rows.append(row)
        print(f"  {t['decided']} {t['symbol']:5} gap {t['gap_pct']:+.1f}% -> 10d {t['net_pct']:+.2f}% "
              f"(vs avg stock {t['excess_pct']:+.2f}%)  Patrick {'YES' if row['through'] else 'no '} "
              f"p={arg['probability']:.2f} conf={arg['confidence']:.2f} ({row['headlines']} headlines)", flush=True)
    res = {"after": a.after, "pool": len(pool), "n": len(rows), "patrick": a.patrick,
           "cost_usd": round(claude.cap.run_spent, 4) if claude else 0.0,
           "compare": compare(rows) if rows else {},
           "compare_excess": compare([{**r, "net_pct": r["excess_pct"]} for r in rows]) if rows else {},
           "pool_avg_net_pct": round(float(np.mean([p["net_pct"] for p in pool])), 3) if pool else None,
           "rows": rows}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
