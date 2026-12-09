"""Study (2026-12-09): does a "wait" answer, or chart-based entry/exit prices, beat what Taylor does now?

What we have now (PR 31): gap-and-go and breakout setups, bought at the next open, 15% stop, held up to 10
sessions. Everything below is scored on the TUNING years first; only the best of each idea is scored once on
the HOLDOUT, and it must clear the real-money bar (beat SPY after costs, 50+ trades, drawdown under 10%) on
both, beat 90% of random twins, and beat today's rule on both.

    python3 examples/wait_and_plans_study.py runs/bars.json.gz runs/wait_plans
"""
import itertools
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np  # noqa: E402

from predictors.signal_lab import Market, Rules, luck_check, periods, simulate  # noqa: E402
from predictors import signals as S  # noqa: E402
from predictors import trade_plans as P  # noqa: E402


def main():
    bars, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    ds, de, hs, he = periods(m)
    f = S._features(m)
    gg = S.gap_go(m, regime=None)
    setups = {
        "gap-and-go": (gg, dict(slots=20, hold=10)),
        "gap-and-go + 12m momentum": ([e for e in gg if f["mom12_1"][e.sym, e.t] > 0], dict(slots=10, hold=10)),
        "breakout": (S.breakout(m), dict(slots=10, hold=10)),
    }
    near = P.gap_go_near_miss(m)
    rows, log = [], []

    def say(s):
        print(s, flush=True)
        log.append(s)

    def rec(part, setup, variant, ev_or_plan, rules, plan_kw=None, holdout=False):
        if plan_kw is None:
            r = simulate(m, ev_or_plan, rules, hs if holdout else ds, he if holdout else de, name=variant)
        else:
            r = P.simulate_plans(m, ev_or_plan, rules, hs if holdout else ds, he if holdout else de, name=variant)
        row = {"part": part, "setup": setup, "variant": variant, "window": "holdout" if holdout else "tuning",
               **{k: getattr(r, k) for k in ("trades", "win_rate", "avg_net_pct", "excess_pct_avg", "excess_t",
                                             "final_equity", "spy_equity", "max_dd_pct", "passed")}, "why": r.why}
        rows.append(row)
        return r

    # ---------------------------------------------------------------- baselines: what Taylor does now
    say("## Today's rule (next open, 15% stop, hold 10)")
    base = {}
    for name, (ev, kw) in setups.items():
        rules = Rules(stop_pct=15.0, **kw)
        base[name] = (rec("base", name, "today", ev, rules), rec("base", name, "today", ev, rules, holdout=True))
        say(f"tuning  {base[name][0].line()}")
        say(f"holdout {base[name][1].line()}")

    # ---------------------------------------------------------------- part 1: "wait"
    say("\n## Part 1: wait (tuning years)")
    tries1 = []
    for name, (ev, kw) in setups.items():
        rules = Rules(stop_pct=15.0, **kw)
        for how, days in itertools.product(("close_up", "above_high", "held_gap"), (1, 2)):
            v = f"wait instead of yes: {how}, {days}d"
            r = rec("wait", name, v, P.wait_events(m, ev, how, days), rules)
            tries1.append((r, name, ("instead_of_yes", how, days)))
            say(r.line())
            if name.startswith("gap-and-go") and name == "gap-and-go":
                v = f"buy now + wait on near misses: {how}, {days}d"
                evs = ev + P.wait_events(m, near, how, days)
                r = rec("wait", name, v, evs, rules)
                tries1.append((r, name, ("near_miss", how, days)))
                say(r.line())

    # ---------------------------------------------------------------- part 2: entry/exit prices
    say("\n## Part 2: chart entry and exit prices (tuning years)")
    tries2 = []
    for name in ("gap-and-go", "breakout"):
        ev, kw = setups[name]
        rules = Rules(**kw)
        for entry, stop, target in itertools.product(P.ENTRIES, P.STOPS, P.TARGETS):
            if target in ("r2", "r3") and stop == "none":
                continue
            pk = dict(entry=entry, stop=stop, target=target)
            v = f"entry {entry}, stop {stop}, target {target}"
            r = rec("plan", name, v, P.planned(m, ev, **pk), rules, plan_kw=pk)
            tries2.append((r, name, pk))
        say(f"{name}: {sum(1 for x in tries2 if x[1] == name)} plans tried")

    n_tried = len(tries1) + len(tries2)
    need_t = math.sqrt(2 * math.log(n_tried))
    say(f"\nTried {n_tried} versions on the tuning years; luck-adjusted bar for 'vs avg stock' t: {need_t:.2f}")

    # ---------------------------------------------------------------- pick the best per idea, holdout once
    def score(r, setup):
        b = base[setup][0]
        return (r.passed, r.final_equity - b.final_equity)

    final = []
    for part, tries in (("wait", tries1), ("plan", tries2)):
        say(f"\n## Best {part} versions on tuning, then the holdout once")
        for setup in sorted({x[1] for x in tries}):
            mine = sorted([x for x in tries if x[1] == setup], key=lambda x: score(x[0], setup), reverse=True)
            say(f"\n{setup}: top 5 on tuning (today's rule ${base[setup][0].final_equity:,.0f}, DD {base[setup][0].max_dd_pct:.1f}%)")
            for r, _, _ in mine[:5]:
                say("  " + r.line())
            r_dev, _, cfg = mine[0]
            ev, kw = setups[setup]
            if part == "wait":
                _, how, days = cfg
                evs = P.wait_events(m, ev, how, days) if cfg[0] == "instead_of_yes" else ev + P.wait_events(m, near, how, days)
                rules = Rules(stop_pct=15.0, **kw)
                r_h = rec("wait", setup, r_dev.name, evs, rules, holdout=True)
                luck = [luck_check(m, evs, rules, a, b) for a, b in ((ds, de), (hs, he))]
            else:
                rules = Rules(**kw)
                pe = P.planned(m, ev, **cfg)
                r_h = rec("plan", setup, r_dev.name, pe, rules, plan_kw=cfg, holdout=True)
                luck = [P.plan_luck_check(m, ev, rules, a, b, cfg) for a, b in ((ds, de), (hs, he))]
            b_dev, b_h = base[setup]
            beats_today = r_dev.final_equity > b_dev.final_equity and r_h.final_equity > b_h.final_equity
            ok = (r_dev.passed and r_h.passed and min(l["beat_share"] for l in luck) >= 0.9
                  and r_dev.excess_t >= need_t)
            say(f"  holdout {r_h.line()}")
            say(f"  today's rule holdout ${b_h.final_equity:,.0f} DD {b_h.max_dd_pct:.1f}%; beat random twins "
                f"{luck[0]['beat_share'] * 100:.0f}% / {luck[1]['beat_share'] * 100:.0f}%; "
                f"beats today's rule both windows: {beats_today}; passes real-money bar: {ok}")
            final.append({"part": part, "setup": setup, "variant": r_dev.name, "tuning": r_dev.final_equity,
                          "tuning_dd": r_dev.max_dd_pct, "holdout": r_h.final_equity, "holdout_dd": r_h.max_dd_pct,
                          "holdout_trades": r_h.trades, "holdout_avg": r_h.avg_net_pct,
                          "today_tuning": b_dev.final_equity, "today_holdout": b_h.final_equity,
                          "spy_tuning": r_dev.spy_equity, "spy_holdout": r_h.spy_equity,
                          "twins": [l["beat_share"] for l in luck], "excess_t": r_dev.excess_t,
                          "beats_today": beats_today, "passes_bar": ok})

    with open(os.path.join(out, "rows.json"), "w") as fh:
        json.dump(rows, fh, indent=1, default=float)
    with open(os.path.join(out, "final.json"), "w") as fh:
        json.dump({"n_tried": n_tried, "need_t": need_t, "final": final}, fh, indent=1, default=float)
    with open(os.path.join(out, "log.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f}s")
