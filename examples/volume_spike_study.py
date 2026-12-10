"""Study (2026-12-10): is an unusual-volume spike a trading signal on stocks?

From a reel about a 12-bot crypto desk with a "volume flow" bot. Everything is scored on the TUNING years
first (2022-10..2025-04); only the best version of each idea, plus one version picked in advance to look like
the reel ("buy any 3x volume spike on an up day, hold 5 days"), is scored once on the HOLDOUT (2025-04..now).
To pass it must clear the real-money bar on both (beat SPY after costs, 50+ trades, drawdown under 10%), beat
90% of random twins on both, and clear the luck bar t = sqrt(2 ln N tried) on tuning.

Part B asks the practical question for Taylor: does adding volume spikes to today's gap-and-go rule, or
demanding heavier volume inside it, beat today's rule?

    python3 examples/volume_spike_study.py runs/bars.json.gz runs/volume_spikes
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
from predictors import volume_spikes as VS  # noqa: E402

EXITS = {  # name: Rules kwargs
    "10 slots, hold 5, no stop": dict(slots=10, hold=5),
    "10 slots, hold 10, 15% stop": dict(slots=10, hold=10, stop_pct=15.0),
    "20 slots, hold 10, 15% stop": dict(slots=20, hold=10, stop_pct=15.0),
    "10 slots, hold 20, 15% stop": dict(slots=10, hold=20, stop_pct=15.0),
    "20 slots, hold 3, no stop": dict(slots=20, hold=3),
}
REEL = ("up", 3.0, "ratio", "none", None, "10 slots, hold 5, no stop")  # picked before any result was seen


def main():
    bars, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    m = Market.load(bars)
    ds, de, hs, he = periods(m)
    rows, log = [], []

    def say(s):
        print(s, flush=True)
        log.append(s)

    def row(part, name, r, window):
        rows.append({"part": part, "variant": name, "window": window,
                     **{k: getattr(r, k) for k in ("trades", "win_rate", "avg_net_pct", "excess_pct_avg", "excess_t",
                                                   "final_equity", "spy_equity", "max_dd_pct", "passed")},
                     "why": r.why})

    # ------------------------------------------------------------ today's rule
    gg = S.gap_go(m, regime=None)
    today_rules = Rules(slots=20, hold=10, stop_pct=15.0)
    b_dev = simulate(m, gg, today_rules, ds, de, name="today: gap-and-go")
    b_h = simulate(m, gg, today_rules, hs, he, name="today: gap-and-go")
    say("## Today's rule (gap-and-go, 20 slots, hold 10, 15% stop)")
    say("tuning  " + b_dev.line())
    say("holdout " + b_h.line())

    # ------------------------------------------------------------ part A: volume spikes on their own
    say("\n## Part A: volume spikes on their own (tuning years)")
    tries = []
    configs = []
    for kind, k, filt in itertools.product(VS.KINDS, (2.0, 3.0, 5.0), ("none", "regime", "trend", "nogap")):
        configs.append((kind, k, "ratio", filt, None))
    for kind, k in itertools.product(("up", "quiet", "down_short"), (2.0, 3.0)):
        configs.append((kind, k, "z", "none", None))
    for top in (3, 5):
        configs.append(("up", 2.0, "ratio", "none", top))
        configs.append(("up", 2.0, "ratio", "regime", top))
    cache = {}
    for cfg in configs:
        ev = VS.spikes(m, cfg[0], cfg[1], cfg[2], cfg[3], cfg[4])
        cache[cfg] = ev
        for ex, kw in EXITS.items():
            name = f"{cfg[0]} {cfg[2]}>={cfg[1]:g} {cfg[3]}{' top' + str(cfg[4]) if cfg[4] else ''} | {ex}"
            r = simulate(m, ev, Rules(**kw), ds, de, name=name)
            row("A", name, r, "tuning")
            tries.append((r, cfg, ex))
    say(f"{len(tries)} versions tried. Passed the bar on tuning: {sum(r.passed for r, _, _ in tries)}")

    # per-kind summary (gross edge before the portfolio, so the reader sees whether there is any signal at all)
    say("\nBest per idea on tuning (passed first, then money):")
    best = {}
    for r, cfg, ex in tries:
        key = cfg[0] + (" top" if cfg[4] else "")
        cur = best.get(key)
        if cur is None or (r.passed, r.final_equity) > (cur[0].passed, cur[0].final_equity):
            best[key] = (r, cfg, ex)
    for key, (r, _, _) in best.items():
        say("  " + r.line())

    # ------------------------------------------------------------ part B: plug into Taylor's gap-and-go
    say("\n## Part B: add to / tighten today's gap-and-go (tuning years)")
    triesB = []
    for k in (3.0, 4.0, 5.0):
        ev = S.gap_go(m, min_vratio=k, regime=None)
        r = simulate(m, ev, today_rules, ds, de, name=f"gap-and-go with volume >= {k:g}x")
        row("B", r.name, r, "tuning")
        triesB.append((r, ev))
    for key in ("up", "strong", "quiet", "dryup", "build"):
        cfg = best[key][1]
        for ns in (20, 30):
            ev = gg + [e for e in cache[cfg]]
            r = simulate(m, ev, Rules(slots=ns, hold=10, stop_pct=15.0), ds, de,
                         name=f"gap-and-go + best '{key}' spikes, {ns} slots")
            row("B", r.name, r, "tuning")
            triesB.append((r, ev, ns))
    for r, *_ in triesB:
        say("  " + r.line())

    n_tried = len(tries) + len(triesB)
    need_t = math.sqrt(2 * math.log(n_tried))
    say(f"\nTried {n_tried} versions on tuning; luck bar for 'vs avg stock' t: {need_t:.2f}")

    # ------------------------------------------------------------ holdout once
    say("\n## Holdout (scored once): best per idea, the reel version, best add-on to gap-and-go")
    final = []

    def judge(label, ev, rules, r_dev):
        r_h = simulate(m, ev, rules, hs, he, name=label)
        row("holdout", label, r_h, "holdout")
        luck = [luck_check(m, ev, rules, a, b) for a, b in ((ds, de), (hs, he))]
        ok = (r_dev.passed and r_h.passed and min(x["beat_share"] for x in luck) >= 0.9 and r_dev.excess_t >= need_t)
        say(f"\n{label}\n  tuning  {r_dev.line()}\n  holdout {r_h.line()}\n  beat random twins "
            f"{luck[0]['beat_share'] * 100:.0f}% / {luck[1]['beat_share'] * 100:.0f}%; passes: {ok}")
        final.append({"label": label, "tuning": r_dev.final_equity, "tuning_spy": r_dev.spy_equity,
                      "tuning_dd": r_dev.max_dd_pct, "tuning_trades": r_dev.trades, "tuning_avg": r_dev.avg_net_pct,
                      "tuning_excess": r_dev.excess_pct_avg, "excess_t": r_dev.excess_t,
                      "holdout": r_h.final_equity, "holdout_spy": r_h.spy_equity, "holdout_dd": r_h.max_dd_pct,
                      "holdout_trades": r_h.trades, "holdout_avg": r_h.avg_net_pct,
                      "holdout_excess": r_h.excess_pct_avg, "twins": [x["beat_share"] for x in luck], "passes": ok})

    for key, (r, cfg, ex) in best.items():
        judge(f"best '{key}': {r.name}", cache[cfg], Rules(**EXITS[ex]), r)
    rc = REEL
    ev = cache[rc[:5]]
    r_dev = next(r for r, cfg, ex in tries if cfg == rc[:5] and ex == rc[5])
    judge(f"reel version: {r_dev.name}", ev, Rules(**EXITS[rc[5]]), r_dev)
    bB = max(triesB, key=lambda x: (x[0].passed, x[0].final_equity))
    rules = Rules(slots=bB[2], hold=10, stop_pct=15.0) if len(bB) == 3 else today_rules
    judge(f"best Taylor add-on: {bB[0].name}", bB[1], rules, bB[0])
    say(f"\ntoday's rule for comparison: tuning ${b_dev.final_equity:,.0f} (DD {b_dev.max_dd_pct:.1f}%), "
        f"holdout ${b_h.final_equity:,.0f} (DD {b_h.max_dd_pct:.1f}%), SPY ${b_h.spy_equity:,.0f}")

    with open(os.path.join(out, "rows.json"), "w") as fh:
        json.dump(rows, fh, indent=1, default=float)
    with open(os.path.join(out, "final.json"), "w") as fh:
        json.dump({"n_tried": n_tried, "need_t": need_t, "final": final,
                   "today": {"tuning": b_dev.final_equity, "holdout": b_h.final_equity}}, fh, indent=1, default=float)
    with open(os.path.join(out, "log.md"), "w") as fh:
        fh.write("\n".join(log) + "\n")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f}s")
