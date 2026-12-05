"""Grade a hard-case test (runs/hard_case_report.json from examples/hard_case.py) with rubric v1.

Same metrics and score mappings as reports/report_card.py (see reports/RUBRIC.md), applied to the
structured results of the hard cases instead of the towers history. Free, no network.

    python3 reports/grade_hard_cases.py runs/hard_case_report.json [--json]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_card import (finish, score_brier, score_cost, score_gap, score_miss_pct, score_rate,  # noqa: E402
                         score_share)


def _side(case):
    p = case.get("proposal") or {}
    return 1 if p.get("side") == "BUY" else -1 if p.get("side") == "SELL" else 0


def _sign(x):
    return (x > 0) - (x < 0)


def grade_debater(name, key, cases, cost=0.0, calls=0):
    hits, briers, misses, voted, passed = [], [], [], [], []
    for c in cases:
        sc, arg = c["scores"].get(name), c.get(key)
        if not sc or not arg or "vote_correct" not in sc:
            continue
        ok = bool(sc["vote_correct"])
        hits.append(ok)
        if sc.get("brier") is not None:
            briers.append(sc["brier"])
        g = (c.get("gate") or {}).get(name) or {}
        (voted if g.get("worth_voting") and c.get("votes") else passed).append(ok)
        trade_ret = c["actual_return_pct"] * _side(c)
        misses.append(abs(arg.get("expected_return_pct", 0.0) - trade_ret))
    return _metrics("predictor", hits, briers, misses, voted, passed, cost, calls)


def grade_clayton(cases):
    hits, briers, misses, voted, passed = [], [], [], [], []
    for c in cases:
        sc, st = c["scores"].get("Clayton") or {}, c["clayton"]
        if c.get("votes"):
            ok = sc.get("vote_correct")
        elif st["direction"] != "flat":
            ok = sc.get("direction_correct")
        else:
            ok = None  # flat/abstain with no vote: not graded
        if sc.get("return_error_pct") is not None:
            misses.append(abs(sc["return_error_pct"]))
        if ok is None:
            continue
        hits.append(bool(ok))
        if sc.get("brier") is not None and st["direction"] != "flat":
            briers.append(sc["brier"])
        g = (c.get("gate") or {}).get("Clayton") or {}
        (voted if g.get("worth_voting") and c.get("votes") else passed).append(bool(ok))
    return _metrics("predictor", hits, briers, misses, voted, passed, 0.0, max(1, len(cases)))


def _metrics(kind, hits, briers, misses, voted, passed, cost, calls):
    m = {}
    if hits:
        rate = sum(hits) / len(hits)
        m["accuracy"] = {"value": f"{rate:.0%} right ({sum(hits)}/{len(hits)})", "score": score_rate(rate)}
    if briers:
        b = sum(briers) / len(briers)
        m["calibration"] = {"value": f"Brier {b:.3f}", "score": score_brier(b)}
    if voted and passed:
        gap = sum(voted) / len(voted) - sum(passed) / len(passed)
        m["pass_discipline"] = {"value": f"{gap:+.0%} (voted {len(voted)}, passed {len(passed)})", "score": score_gap(gap)}
    if misses:
        avg = sum(misses) / len(misses)
        m["magnitude"] = {"value": f"avg miss {avg:.2f}% of price", "score": score_miss_pct(avg)}
    if calls:
        m["cost"] = {"value": f"${cost:.4f} total, ${cost / calls:.4f}/call", "score": score_cost(cost / calls)}
    return finish(kind, m, len(hits), [])


def grade_cameron(cases):
    cams = [c for c in cases if c.get("cameron")]
    items = sum(c["cameron"]["items"] for c in cams)
    m = {}
    if items:
        linked = sum(c["cameron"]["items_with_link"] for c in cams)
        unc = sum(c["cameron"]["items_with_uncertainty"] for c in cams)
        cost = sum(c["cameron"]["cost_usd"] for c in cams)
        m["sourcing"] = {"value": f"{linked}/{items} with a real source link", "score": score_share(linked / items)}
        m["uncertainty"] = {"value": f"{unc}/{items} state their uncertainty", "score": score_share(unc / items)}
        m["cost"] = {"value": f"${cost:.4f} total, ${cost / items:.4f}/item", "score": score_cost(cost / items)}
    if cases:
        m["coverage"] = {"value": f"{len(cams)}/{len(cases)} rounds", "score": score_share(len(cams) / len(cases))}
    leans = [(_sign(c["cameron"]["lean"]), _sign(c["actual_return_pct"])) for c in cams if c["cameron"]["lean"]]
    notes = []
    if leans:
        rate = sum(a == b for a, b in leans) / len(leans)
        m["lean_accuracy"] = {"value": f"lean right {sum(a == b for a, b in leans)}/{len(leans)} rounds",
                              "score": score_rate(rate)}
    neutral = len(cams) - len(leans)
    if neutral:
        notes.append(f"{neutral} round(s) with a neutral lean (not graded).")
    g = finish("research", m, items, notes)
    return g


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rep = json.loads(Path(args.report).read_text())
    cases = [c for c in rep["cases"] if not c.get("error")]
    spend = rep.get("spend", {})
    grades = {
        "Cameron": grade_cameron(cases),
        "Patrick": grade_debater("Patrick", "patrick", cases, spend.get("claude_usd", 0.0), spend.get("claude_calls", 0)),
        "Clayton": grade_clayton(cases),
        "Matthew (free stand-in)": grade_debater("Matthew", "matthew_standin", cases, 0.0, len(cases)),
    }
    if args.json:
        print(json.dumps(grades, indent=2))
        return 0
    for name, g in grades.items():
        print(f"\n{name}: {g['grade']} (score {g['score']}, {g['sample']} graded)")
        for k, v in g["metrics"].items():
            print(f"  {k:16} {v['score']:5.1f}  {v['value']}")
        for n in g["notes"]:
            print(f"  note: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
