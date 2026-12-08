"""Weekly self-search: try new trading rules, re-check the ones found earlier on new days, learn from the
agents' own proposals. Free, offline. See predictors/signal_search.py.

    python3 examples/signal_search.py --bars runs/bars.json.gz --registry runs/signal_registry.json \
        [--ledger ledger.jsonl] [--new 120] --report runs/search_report.md
"""
import argparse
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import numpy as np  # noqa: E402

from predictors.signal_lab import Market  # noqa: E402
from predictors.signal_search import MENU, add_watch, feature_matrix, forward_check, needed_t, search  # noqa: E402


def own_trades(m, ledger_rows, hold=1):
    """The agents' own proposals (traded or vetoed) with their entry features and what they would have made:
    entry at the next open after the case day, exit at the close `hold` sessions later. Vetoed ideas count
    too: the point is to learn which kinds of ideas work, not only which ones got through the vote."""
    cases, out = {}, []
    for r in ledger_rows:
        if r.get("kind") == "case":
            cases[r["run_id"]] = r["data"].get("as_of")
    for r in ledger_rows:
        if r.get("kind") != "proposal":
            continue
        d, day = r["data"], cases.get(r["run_id"])
        sym = d.get("symbol")
        if not day or sym not in m.si or day not in m.ix:
            continue
        s, t = m.si[sym], m.ix[day]
        if t + hold >= len(m.dates):
            continue
        side = 1 if str(d.get("side", "")).upper() == "BUY" else -1
        net = side * (m.C[s, t + hold] / m.O[s, t + 1] - 1) * 100 - 0.1
        if not np.isfinite(net):
            continue
        feats = {k: float(feature_matrix(m, k)[s, t]) for k in MENU if np.isfinite(feature_matrix(m, k)[s, t])}
        out.append({"symbol": sym, "day": day, "side": side, "net_pct": float(net), "features": feats})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bars", required=True)
    ap.add_argument("--registry", required=True, help="JSON file kept between runs (created if missing)")
    ap.add_argument("--ledger", help="the agents' ledger.jsonl (daily-rounds branch)")
    ap.add_argument("--new", type=int, default=120, help="new rules to try this run")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--report", help="write a short markdown summary here")
    a = ap.parse_args(argv)
    m = Market.load(a.bars)
    reg = json.load(open(a.registry)) if os.path.exists(a.registry) else {"tried": 0, "rules": {}, "runs": []}
    trades = []
    if a.ledger and os.path.exists(a.ledger):
        trades = own_trades(m, [json.loads(x) for x in open(a.ledger) if x.strip()])
    print(f"{len(trades)} of the agents' own proposals scored for hypotheses")
    seed = a.seed if a.seed is not None else random.randrange(1 << 30)
    add_watch(reg)
    before = {k: v.get("status") for k, v in reg["rules"].items()}
    forward_check(m, reg)
    search(m, reg, n_new=a.new, seed=seed, own_trades=trades, today=m.dates[-1])
    changed = {k: v["status"] for k, v in reg["rules"].items() if before.get(k) != v["status"] and v["status"] != "tried"}
    reg.setdefault("runs", []).append({"through": m.dates[-1], "seed": seed, "tried_total": reg["tried"],
                                       "own_proposals": len(trades), "changed": changed})
    with open(a.registry, "w") as f:
        json.dump(reg, f, indent=1, default=float)
    if a.report:
        with open(a.report, "w") as f:
            f.write(summary(reg))
        print(open(a.report).read())


def summary(reg):
    rules = reg["rules"]
    by = {}
    for r in rules.values():
        by.setdefault(r["status"], []).append(r)
    last = reg["runs"][-1]
    out = ["# Signal search", "",
           f"Through {last['through']}: {reg['tried']} rules tried so far; a new rule now needs a tuning-years "
           f"excess t-stat of {needed_t(reg['tried']):.1f} to be checked on the holdout.",
           f"Own proposals used for ideas: {last['own_proposals']}.", ""]
    for st, title in (("ready", "Ready (passed forward days too)"), ("forward", "Being checked on new days"),
                      ("holdout_failed", "Looked good, failed the holdout"), ("retired", "Retired")):
        items = by.get(st, [])
        out.append(f"**{title}: {len(items)}**")
        for r in items[:8]:
            fw = r.get("forward") or {}
            out.append(f"- {r['text']} (found {r.get('found')}, {r.get('origin')}; tuning excess t {r['dev']['excess_t']:+.1f}"
                       + (f"; forward {fw.get('trades')} trades ${fw.get('final_equity', 0):,.0f} vs SPY ${fw.get('spy_equity', 0):,.0f}" if fw else "") + ")")
        out.append("")
    best = sorted((r for r in rules.values() if r["status"] == "tried"), key=lambda r: -r["dev"]["excess_t"])[:3]
    out.append("Closest misses: " + "; ".join(f"{r['text']} (t {r['dev']['excess_t']:+.1f})" for r in best))
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    main()
