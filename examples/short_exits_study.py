"""Short exits study (2026-12-08): the short setups with quick exits (1-3 day holds, cover on the first up
day, trailing stops), 1%/year borrow cost, on the tuning years only; the best by tuning is scored once on
the holdout. Backtest only.

    python3 examples/short_exits_study.py runs/bars.json.gz
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from predictors import signals as S  # noqa: E402
from predictors.signal_lab import Market, Rules, luck_check, periods, simulate  # noqa: E402

m = Market.load(sys.argv[1])
ds, de, hs, he = periods(m)
fams = {}
for bear in (False, True):
    b = " bear-only" if bear else ""
    fams["gap-down" + b] = S.gap_down(m, bear=bear)
    fams["breakdown" + b] = S.breakdown(m, bear=bear)
    fams["fade 5-day runup" + b] = S.fade_runup(m, bear=bear)
    fams["momentum losers" + b] = S.momentum_losers(m, every=5, bear=bear)
exits = {"hold 1": dict(hold=1), "hold 2": dict(hold=2), "hold 3": dict(hold=3),
         "cover on first up day (max 10)": dict(hold=10, exit_on_turn=True),
         "cover on first up day (max 5)": dict(hold=5, exit_on_turn=True),
         "trail 3% (max 10)": dict(hold=10, trail_pct=3.0), "trail 5% (max 20)": dict(hold=20, trail_pct=5.0)}
res = []
for name, ev in fams.items():
    for en, ek in exits.items():
        for slots in (10, 20):
            r = simulate(m, ev, Rules(slots=slots, **ek), ds, de, name=f"{name} | {en} | {slots} slots")
            res.append((r, name, en, slots))
print(f"short variants tried on the tuning years: {len(res)}; passed: {sum(r.passed for r, *_ in res)}")
for r, *_ in sorted(res, key=lambda x: -x[0].final_equity)[:12]:
    print(r.line())
best = max(res, key=lambda x: (x[0].passed, x[0].final_equity if x[0].max_dd_pct < 10 else 0, x[0].excess_t))
r, name, en, slots = best
print("\nbest by tuning years, scored once on the holdout:")
rules = Rules(slots=slots, **exits[en])
h = simulate(m, fams[name], rules, hs, he, name=f"{name} | {en} | {slots} slots")
lc = luck_check(m, fams[name], rules, hs, he, seeds=20)
print(h.line(), f"| beat {lc['beat_share'] * 100:.0f}% of random shorts")
