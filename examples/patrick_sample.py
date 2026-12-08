"""Paid, capped: does Patrick (Claude) pick the winners among the backtest's trades?

The free backtest replays Clayton and Taylor on years of prices. Patrick is a language model, so he is
too costly to replay thousands of times, and on days before his training cutoff he may simply remember
what happened. This script takes a random sample of the backtest's trades decided AFTER the cutoff
(default 2026-07-01), rebuilds each case as it looked at the decision close (prices + Dillon's Alpaca
headlines published before the close; leak audit before any paid call), asks Patrick for his bull case
(one call per trade), and checks whether the trades he would let through did better than the rest.

    python3 examples/patrick_sample.py runs/backtest/trades.jsonl --n 40 --claude-limit 3.00 --allow-spend
    python3 examples/patrick_sample.py runs/backtest/trades.jsonl --n 3     # free: mock Patrick

Patrick "lets a trade through" when he says it is worth a vote with >= 50% confidence and gives >= 50%
odds it makes money (what his gate and yes vote need). Matthew (Drew's) and Cameron (paid X search,
which leaked late posts in earlier replays) are not part of this sample.
"""
import argparse
import json
import math
import random
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.hard_case import leak_audit  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BULL, DebateAgent, StatsAgent, Taylor  # noqa: E402
from predictors.market_data import MarketDataError, alpaca_cases  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.round import public_view  # noqa: E402


def lets_through(arg):
    return bool(arg["worth_voting"]) and arg["confidence"] >= 0.5 and arg["probability"] >= 0.5


def compare(rows):
    yes = [r["net_pct"] for r in rows if r["through"]]
    no = [r["net_pct"] for r in rows if not r["through"]]

    def stat(xs):
        return {"trades": len(xs), "avg_net_pct": round(statistics.mean(xs), 3) if xs else None,
                "win_rate": round(sum(x > 0 for x in xs) / len(xs), 3) if xs else None}

    out = {"all": stat(yes + no), "patrick_yes": stat(yes), "patrick_no": stat(no)}
    if len(yes) > 1 and len(no) > 1:
        se = math.sqrt(statistics.variance(yes) / len(yes) + statistics.variance(no) / len(no))
        out["difference_pct"] = round(statistics.mean(yes) - statistics.mean(no), 3)
        out["difference_t"] = round(out["difference_pct"] / se, 2) if se > 0 else 0.0
    ps = [r["probability"] for r in rows]
    if len(rows) > 2 and statistics.pstdev(ps) > 0:
        out["probability_vs_result_corr"] = round(statistics.correlation(ps, [r["net_pct"] for r in rows]), 3)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("trades")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--after", default="2026-07-01", help="only trades decided on/after this day (Patrick's cutoff)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--patrick", choices=["mock", "claude"], default="mock")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--claude-limit", type=float, default=3.00)
    ap.add_argument("--effort", default="high")
    ap.add_argument("--feed", default="iex")
    ap.add_argument("--out", default="runs/patrick_sample.json")
    a = ap.parse_args(argv)
    trades = [json.loads(x) for x in Path(a.trades).read_text().splitlines() if x.strip()]
    pool = [t for t in trades if t["decided"] >= a.after and not t.get("skipped_by_lessons")]
    sample = sorted(random.Random(a.seed).sample(pool, min(a.n, len(pool))), key=lambda t: t["decided"])
    print(f"{len(pool)} backtest trades decided on/after {a.after}; sampling {len(sample)}")
    claude = None
    if a.patrick == "claude":
        claude = ClaudeProvider(effort=a.effort, allow_spend=a.allow_spend, max_tokens=5000,
                                cap=SpendCap(run_limit=a.claude_limit, total_limit=a.claude_limit,
                                             log_path="runs/patrick_sample_spend.jsonl"))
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
        stats = clayton.predict(pub)
        proposal = Taylor().propose(pub, stats) or {}
        proposal.update(symbol=t["symbol"], side=t["side"], entry_usd=pub["prior_closes_usd"][-1],
                        horizon=pub["horizon"], stop_loss_pct=5.0, qty=proposal.get("qty", 1),
                        why=f"the backtest's scan picked it: Clayton's walk-forward model expects "
                            f"{t['expected_pct']:+.2f}% (z {t['z']:+.2f})")
        try:
            arg = patrick.argue(pub, proposal, stats)
        except (SpendCapError, ClaudeError) as e:
            print(f"Stopped: {e}")
            break
        row = {"symbol": t["symbol"], "decided": t["decided"], "side": t["side"], "net_pct": t["net_pct"],
               "headlines": len(case["research"]), "confidence": arg["confidence"],
               "worth_voting": arg["worth_voting"], "probability": arg["probability"],
               "through": lets_through(arg), "summary": arg["summary"]}
        rows.append(row)
        print(f"  {t['decided']} {t['side']:4} {t['symbol']:5} result {t['net_pct']:+.2f}%  Patrick "
              f"{'YES' if row['through'] else 'no '} p={arg['probability']:.2f} conf={arg['confidence']:.2f} "
              f"({row['headlines']} headlines)")
    res = {"after": a.after, "n": len(rows), "patrick": a.patrick,
           "cost_usd": round(claude.cap.run_spent, 4) if claude else 0.0, "compare": compare(rows) if rows else {},
           "rows": rows}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
