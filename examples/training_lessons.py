"""Lessons from the training reps (examples/training_reps.py), learned on earlier days and checked on later ones.

For every setup family: did Patrick's yes/no add value? The ideas he backed vs the ones he vetoed, measured
against the average stock over the same hold. A lesson is drawn only from the LEARN days (before --split),
then checked on the later CHECK days by applying it mechanically: where his vetoes cost money, take every
idea of that setup; elsewhere, keep his yes/no. The lesson ships only if it also helped on the CHECK days.

    python3 examples/training_lessons.py runs/reps.json --split 2026-09-30 --out runs/training_lessons.json
"""
import argparse
import json
import statistics as st
import sys
from pathlib import Path

MIN_EACH = 8      # ideas he backed AND ideas he vetoed, per setup, before any lesson
MIN_GAP = 1.0     # percentage points between the two groups


def avg(xs):
    return round(st.mean(xs), 3) if xs else None


def judge_value(rows):
    yes = [r["excess_pct"] for r in rows if r["through"]]
    no = [r["excess_pct"] for r in rows if not r["through"]]
    return {"n": len(rows), "yes": len(yes), "no": len(no), "yes_excess": avg(yes), "no_excess": avg(no),
            "all_excess": avg(yes + no),
            "gap": round(st.mean(yes) - st.mean(no), 3) if yes and no else None}


def lessons_from(rows, setups):
    out = {}
    for s in setups:
        v = judge_value([r for r in rows if r["setup"] == s])
        if v["yes"] < MIN_EACH or v["no"] < MIN_EACH or v["gap"] is None or abs(v["gap"]) < MIN_GAP:
            continue
        out[s] = "trust_rule" if v["gap"] < 0 else "trust_judgment"
    return out


def policy_excess(rows, lessons):
    """Average excess per idea taken, when the lessons are applied mechanically."""
    taken = [r["excess_pct"] for r in rows if (lessons.get(r["setup"]) == "trust_rule" or r["through"])]
    return avg(taken), len(taken)


TEXT = {
    "trust_rule": ("On {name} ideas your vetoes have cost money: the ones you rejected beat the ones you backed by "
                   "{gap:.1f} points vs the average stock ({no} vetoed, {yes} backed). Say no only for a concrete, "
                   "dated reason in the research, not because the move already looks big."),
    "trust_judgment": ("On {name} ideas your judgment has added value: the ones you backed beat the ones you "
                       "rejected by {gap:.1f} points vs the average stock. Keep checking them the same way."),
}
NAMES = {"gap_and_go": "gap-and-go", "dip": "dip-buying", "breakout": "breakout", "momentum": "momentum",
         "earnings_move": "post-earnings", "random": "control (random stock)"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("reps")
    ap.add_argument("--split", default="2026-09-30", help="learn on days up to this one, check on later days")
    ap.add_argument("--live", help="settled.jsonl from examples/live_reps.py (today's real setups, once settled)")
    ap.add_argument("--out", default="runs/training_lessons.json")
    a = ap.parse_args(argv)
    rows = json.loads(Path(a.reps).read_text())["rows"]
    if a.live and Path(a.live).exists():
        rows += [json.loads(x) for x in Path(a.live).read_text().splitlines() if x.strip()]
    rows = [r for r in rows if r.get("patrick", "claude") == "claude"]
    for r in rows:
        r.setdefault("setup", "gap_and_go")
    setups = sorted({r["setup"] for r in rows})
    learn = [r for r in rows if r["decided"] <= a.split]
    check = [r for r in rows if r["decided"] > a.split]
    lessons = lessons_from(learn, setups)
    report = {"split": a.split, "rows": len(rows), "live_rows": sum(r.get("source") == "live" for r in rows), "learn_rows": len(learn), "check_rows": len(check),
              "by_setup": {s: {"all": judge_value([r for r in rows if r["setup"] == s]),
                               "learn": judge_value([r for r in learn if r["setup"] == s]),
                               "check": judge_value([r for r in check if r["setup"] == s])} for s in setups}}
    probs = [r["probability"] for r in rows]
    report["calibration"] = {"avg_probability": avg(probs),
                             "beat_avg_stock_rate": avg([1.0 if r["excess_pct"] > 0 else 0.0 for r in rows])}
    before = policy_excess(check, {})
    after = policy_excess(check, lessons)
    report["check"] = {"patrick_as_is": {"avg_excess": before[0], "ideas": before[1]},
                       "with_lessons": {"avg_excess": after[0], "ideas": after[1]},
                       "rule_alone": {"avg_excess": avg([r["excess_pct"] for r in check]), "ideas": len(check)}}
    helped = after[0] is not None and before[0] is not None and after[0] > before[0]
    texts = []
    if helped:
        for s, kind in lessons.items():
            v = report["by_setup"][s]["learn"]
            texts.append(TEXT[kind].format(name=NAMES.get(s, s), gap=abs(v["gap"]), yes=v["yes"], no=v["no"]))
    report["lessons"] = lessons
    report["shipped"] = helped
    report["agents"] = {"Patrick": texts}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
