"""A/B test: is Patrick as good at a cheaper effort level? Replays past real rounds, no leaks.

    python3 examples/effort_ab.py --state data/daily --efforts high,medium --allow-spend --limit 7.00 --out data/ab

For every settled real round in the daily-rounds records that had a trade proposal, Patrick is asked again,
once per effort level, with exactly what he could see on the decision day: the public case recorded in the
ledger at the time (prices up to the decision day and the research as it came in; never the outcome), Clayton's
recorded forecast, Taylor's recorded proposal and Matthew's recorded argument. He argues the bull case (chance
the trade makes money + whether it's worth a vote), then votes. No debate and no lessons, the same for every arm,
so the only difference is the effort level. Effort order alternates by round so neither arm always runs first.

Scored against what really happened: vote right (yes and the trade made money, or no and it didn't), Brier of
his stated chance, pass rate, cost per round. Paid (Claude), capped by --limit.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.claude_provider import ClaudeError, ClaudeProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BULL, DebateAgent  # noqa: E402

PRACTICE = {"ACME", "ELM", "ORIN", "THIN"}


def load_rounds(root):
    """[(run_id, pub, stats, proposal, matthew_argument, profitable)] for settled real rounds with a proposal."""
    root = Path(root)
    led = {}
    for line in (root / "ledger.jsonl").read_text().splitlines():
        r = json.loads(line)
        led.setdefault(r["run_id"], {}).setdefault((r["kind"], r.get("agent")), r["data"])
    out = []
    for f in sorted(root.glob("settled/*/*.json")):
        s = json.loads(f.read_text())
        rid, o = s["run_id"], s.get("outcome") or {}
        rec = led.get(rid, {})
        pub, prop = rec.get(("case", None)), s.get("proposal")
        mat = (s.get("arguments") or {}).get("Matthew")
        ret = o.get("trade_return_pct")
        if not pub or not prop or prop.get("skipped") or not mat or ret is None or s["ticker"] in PRACTICE:
            continue
        if "outcome" in pub:
            raise SystemExit(f"{rid}: the recorded case holds an outcome, refusing to replay (leak)")
        out.append((rid, pub, s["stats"], prop, mat, ret > 0))
    return out


def ask(provider, pub, stats, prop, mat):
    p = DebateAgent(BULL, provider)
    a = p.argue(pub, prop, stats)
    b = p.ballot(a, "Matthew", mat, prop, stats)
    return {"probability": a["probability"], "worth_voting": a["worth_voting"], "vote": b["vote"],
            "summary": a["summary"][:300], "reason": b["reason"][:300]}


def summarize(rows, efforts):
    res = {}
    for e in efforts:
        rs = [r for r in rows if e in r["arms"]]
        if not rs:
            continue
        arm = [(r["arms"][e], r["profitable"]) for r in rs]
        res[e] = {
            "rounds": len(rs),
            "vote_right": sum((a["vote"] == "yes") == y for a, y in arm),
            "brier": round(sum((a["probability"] - y) ** 2 for a, y in arm) / len(arm), 4),
            "yes_votes": sum(a["vote"] == "yes" for a, _ in arm),
            "passes": sum(not a["worth_voting"] for a, _ in arm),
            "avg_probability": round(sum(a["probability"] for a, _ in arm) / len(arm), 3),
            "cost_usd": round(sum(r["costs"][e] for r in rs), 4),
            "cost_per_round": round(sum(r["costs"][e] for r in rs) / len(rs), 4),
        }
    both = [r for r in rows if all(e in r["arms"] for e in efforts)]
    if len(efforts) == 2 and both:
        a, b = efforts
        res["agreement"] = {"rounds": len(both),
                            "same_vote": sum(r["arms"][a]["vote"] == r["arms"][b]["vote"] for r in both),
                            "same_pass": sum(r["arms"][a]["worth_voting"] == r["arms"][b]["worth_voting"] for r in both),
                            "avg_abs_probability_gap": round(sum(abs(r["arms"][a]["probability"] - r["arms"][b]["probability"])
                                                                 for r in both) / len(both), 3)}
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True, help="daily-rounds records folder")
    ap.add_argument("--efforts", default="high,medium")
    ap.add_argument("--limit", type=float, default=7.0, help="USD cap for the whole test")
    ap.add_argument("--max-rounds", type=int, default=0)
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--out", default="ab-out")
    a = ap.parse_args(argv)
    efforts = [e.strip() for e in a.efforts.split(",") if e.strip()]
    rounds = load_rounds(a.state)
    if a.max_rounds:
        rounds = rounds[: a.max_rounds]
    print(f"{len(rounds)} settled real rounds with a proposal; efforts {efforts}; cap ${a.limit:.2f}")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cap = SpendCap(run_limit=a.limit, total_limit=a.limit, log_path=str(out / "spend.jsonl"))
    providers = {e: ClaudeProvider(effort=e, cap=cap, allow_spend=a.allow_spend) for e in efforts}
    rows = []
    try:
        for i, (rid, pub, stats, prop, mat, ok) in enumerate(rounds):
            row = {"run_id": rid, "side": prop["side"], "profitable": ok, "arms": {}, "costs": {}}
            for e in (efforts if i % 2 == 0 else efforts[::-1]):
                before = sum(c["cost_usd"] for c in providers[e].calls)
                try:
                    row["arms"][e] = ask(providers[e], pub, stats, prop, mat)
                except ClaudeError as err:
                    print(f"  {rid} {e}: {err}")
                row["costs"][e] = round(sum(c["cost_usd"] for c in providers[e].calls) - before, 4)
            rows.append(row)
            print(f"{rid}: {'profit' if ok else 'loss'} | " + " | ".join(
                f"{e} p={r['probability']:.2f} vote={r['vote']} pass={not r['worth_voting']} ${row['costs'][e]:.3f}"
                for e, r in row["arms"].items()))
    except SpendCapError as err:
        print(f"Stopped at the cap: {err}")
    res = summarize(rows, efforts)
    (out / "rows.json").write_text(json.dumps(rows, indent=1))
    (out / "summary.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
