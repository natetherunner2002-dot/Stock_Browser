"""Practice review: turn every practice mistake into a warning sign the agents watch for later.

A mistake is a trade Patrick backed that lost money, or one he turned down that made money (more than
--min-move % either way). For each, a cheap model (claude-haiku-5-5, a fraction of a cent) reads the setup,
Patrick's own reasoning at the time and what actually happened, and writes one warning sign: what to look
out for next time. Signs are grouped by setup and side, counted, and saved; signs seen 2+ times are the
ones to trust most. Hindsight is used ON PURPOSE here (this is the post-mortem); nothing here is shown to an
agent before a decision it is scoring.

    python3 examples/practice_review.py runs/practice_week.json --allow-spend --out runs/practice_lessons.json
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.claude_provider import ClaudeError, ClaudeProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.providers import ModelRequest  # noqa: E402

CATEGORIES = ["overlooked_information", "already_priced_in", "flawed_assumption", "too_cautious",
              "wrong_side_of_market", "bad_luck_or_noise"]
SCHEMA = {"type": "object", "additionalProperties": False,
          "required": ["category", "warning_sign"],
          "properties": {"category": {"type": "string", "enum": CATEGORIES},
                         "warning_sign": {"type": "string", "maxLength": 220}}}
SYSTEM = ("You coach a trading agent after practice. Given one practice trade idea, the agent's reasoning at the "
          "time, and what happened next, name the single most useful warning sign for next time: something "
          "the agent could have checked BEFORE deciding, phrased as a short rule of thumb (one sentence, no "
          "ticker names, no dates). If the outcome looks like ordinary noise that nothing could have flagged, "
          "say so and pick bad_luck_or_noise.")


def mistakes(rows, min_move):
    out = []
    for r in rows:
        if r.get("patrick") != "claude":
            continue
        if r["through"] and r["net_pct"] < -min_move:
            out.append((r, "backed it and it lost"))
        elif not r["through"] and r["net_pct"] > min_move:
            out.append((r, "turned it down and it made money"))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("practice")
    ap.add_argument("--min-move", type=float, default=0.3)
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--claude-limit", type=float, default=0.30)
    ap.add_argument("--out", default="runs/practice_lessons.json")
    a = ap.parse_args(argv)
    rows = json.loads(Path(a.practice).read_text())["rows"]
    todo = mistakes(rows, a.min_move)
    print(f"{len(rows)} practice ideas, {len(todo)} mistakes to review")
    claude = ClaudeProvider(model="claude-haiku-5-5", effort="low", allow_spend=a.allow_spend, max_tokens=1500,
                            cap=SpendCap(run_limit=a.claude_limit, total_limit=a.claude_limit,
                                         log_path="runs/practice_review_spend.jsonl"))
    reviews = []
    for r, what in todo:
        prompt = (f"Setup: {r['why']}\nTrade: {r['side']} {r['symbol']}, decided at the close of {r['decided']}, "
                  f"held {r['hold']} session(s).\nAgent's call: {'YES (back it)' if r['through'] else 'NO (skip it)'}, "
                  f"probability of profit {r['probability']:.2f}, confidence {r['confidence']:.2f}, "
                  f"{r.get('headlines', 0)} headlines seen.\nAgent's reasoning: {r.get('summary', '')[:900]}\n"
                  f"What happened: the trade returned {r['net_pct']:+.2f}% after costs "
                  f"({r['excess_pct']:+.2f}% vs the average stock). The agent {what}.")
        try:
            txt = claude.generate(ModelRequest(agent="Coach", task="review", system=SYSTEM, prompt=prompt,
                                               schema=SCHEMA, context={"ticker": r["symbol"]}))
            v = json.loads(txt)
        except (SpendCapError, ClaudeError) as e:
            print(f"Stopped: {e}")
            break
        except ValueError:
            continue
        reviews.append({"setup": r["setup"], "side": r["side"], "symbol": r["symbol"], "decided": r["decided"],
                        "mistake": what, "net_pct": r["net_pct"], **v})
        print(f"  {r['setup']:21} {r['symbol']:5} {what}: [{v['category']}] {v['warning_sign']}")
    by = defaultdict(list)
    for v in reviews:
        by[(v["setup"], v["mistake"])].append(v)
    groups = []
    for (setup, what), vs in sorted(by.items()):
        cats = Counter(v["category"] for v in vs)
        top = cats.most_common(1)[0][0]
        signs = [v["warning_sign"] for v in vs if v["category"] == top]
        groups.append({"setup": setup, "mistake": what, "cases": len(vs), "main_cause": top,
                       "causes": dict(cats), "warning_signs": signs[:3],
                       "trust": "repeat" if len(vs) >= 2 and top != "bad_luck_or_noise" else "one-off"})
    total = {"ideas": len(rows), "backed": sum(r["through"] for r in rows),
             "backed_avg_pct": round(sum(r["net_pct"] for r in rows if r["through"]) / max(1, sum(r["through"] for r in rows)), 3),
             "skipped_avg_pct": round(sum(r["net_pct"] for r in rows if not r["through"]) / max(1, sum(not r["through"] for r in rows)), 3),
             "mistakes": len(todo), "reviewed": len(reviews), "cost_usd": round(claude.cap.run_spent, 4)}
    watch = [f"{g['setup'].replace('_', ' ')}: {g['warning_signs'][0]}" for g in groups
             if g["trust"] == "repeat" and g["warning_signs"]]
    res = {"summary": total, "groups": groups, "reviews": reviews, "agents": {"Patrick": watch[:5]}}
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(json.dumps({"summary": total, "watch_outs": watch}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
