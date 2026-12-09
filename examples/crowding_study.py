"""Crowded-trade study (2026-12-09): does "fade the crowd once momentum weakens" work on US stocks?

    python3 examples/crowding_study.py --bars runs/bars.json.gz --si runs/short_interest.json.gz --out runs/crowding

Families (predictors/crowding.py): buy crowded shorts when price turns up (squeeze), short crowded shorts when
price turns down (follow the shorts), short crowded run-ups when momentum fades (with and without low short
interest). Every variant is scored on the tuning years first; the holdout is scored once, for variants that
pass tuning plus the 3 best by edge over the average stock (shown for information). Same bar as every signal:
beat SPY after costs, 50+ trades, drawdown under 10%, and beat 90% of random twins.
"""
import argparse, json, math, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
from predictors.signal_lab import Market, Rules, simulate, periods, luck_check, to_json
from predictors import crowding as K


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", required=True); ap.add_argument("--si", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    m = Market.load(a.bars)
    sh = K.load_short_interest(m, a.si)
    ds, de, hs, he = periods(m)
    cov = lambda s, e: float(np.isfinite(sh["dtc"][:, s:e + 1]).mean() * 100)
    lines = [f"# Crowded-trade study ({m.dates[-1]})", "",
             f"Tuning {m.dates[ds]}..{m.dates[de]}, holdout {m.dates[hs]}..{m.dates[he]}. {len(m.syms)} stocks.",
             f"Short interest coverage (stock-days with a usable FINRA file): tuning {cov(ds, de):.0f}%, holdout {cov(hs, he):.0f}%.", ""]
    dtc = sh["dtc"][:, ds:de + 1]
    lines.append(f"Days-to-cover in tuning: median {np.nanmedian(dtc):.1f}, 90th pct {np.nanpercentile(dtc, 90):.1f}, 99th {np.nanpercentile(dtc, 99):.1f}")
    lines.append("")
    fams = {}
    for top in (0.05, 0.10):
        for trig in ("up_cross20", "up_hi10", "up_bounce"):
            for meas in ("dtc", "si_vol"):
                fams[f"squeeze top{int(top*100)}% {meas} {trig}"] = K.crowded_short_squeeze(m, top, trig, meas)
        for trig in ("dn_cross5", "dn_lo10"):
            fams[f"follow shorts top{int(top*100)}% {trig}"] = K.follow_the_shorts(m, top, trig)
            fams[f"follow shorts top{int(top*100)}% {trig} bear"] = K.follow_the_shorts(m, top, trig, bear=True)
    for top in (0.02, 0.05):
        for trig in ("dn_cross5", "dn_lo10", "dn_2down"):
            for low in (False, True):
                fams[f"fade run-up top{top*100:.0f}% {trig}{' lowSI' if low else ''}"] = K.fade_crowded_long(m, top, trig, low)
            fams[f"fade run-up top{top*100:.0f}% {trig} bear"] = K.fade_crowded_long(m, top, trig, bear=True)
    grids = ((10, 5, None), (20, 10, None), (10, 10, 8), (10, 20, None))
    res = []
    for name, ev in fams.items():
        for slots, hold, stop in grids:
            r = simulate(m, ev, Rules(slots=slots, hold=hold, stop_pct=stop), ds, de, name=f"{name} s{slots}h{hold}st{stop}")
            res.append((r, name, (slots, hold, stop)))
    n = len(res)
    need_t = math.sqrt(2 * math.log(n))
    lines += [f"## Tuning years: {n} variants (signal families {len(fams)} x rule shapes {len(grids)})",
              f"Edge needed to beat luck from trying {n} variants: t >= {need_t:.2f} vs the average stock.",
              f"Passed the money bar on tuning: {sum(r.passed for r, *_ in res)}. With t >= {need_t:.2f} as well: {sum(r.passed and r.excess_t >= need_t for r, *_ in res)}.", "",
              "Best 15 by edge over the average stock:", "```"]
    ranked = sorted(res, key=lambda x: -x[0].excess_t)
    lines += [r.line() for r, *_ in ranked[:15]] + ["```", ""]
    by_fam = {}
    for r, name, g in res:
        k = name.split(" top")[0]
        by_fam.setdefault(k, []).append(r)
    lines.append("By family (tuning): variants, passed, median avg/trade, median edge vs avg stock, best $")
    for k, rs in by_fam.items():
        lines.append(f"- {k}: {len(rs)}, {sum(r.passed for r in rs)} passed, avg {np.median([r.avg_net_pct for r in rs]):+.2f}%/trade, "
                     f"edge {np.median([r.excess_pct_avg for r in rs]):+.2f}%, best ${max(r.final_equity for r in rs):,.0f} (SPY ${rs[0].spy_equity:,.0f})")
    lines.append("")
    chosen = [x for x in ranked if x[0].passed][:5]
    for x in ranked[:3]:
        if x not in chosen:
            chosen.append(x)
    lines += ["## Holdout (scored once) + random twins", "```"]
    out = []
    for r, name, (slots, hold, stop) in chosen:
        rules = Rules(slots=slots, hold=hold, stop_pct=stop)
        ev = fams[name]
        h = simulate(m, ev, rules, hs, he, name=r.name)
        lt = luck_check(m, ev, rules, ds, de, seeds=20)
        lh = luck_check(m, ev, rules, hs, he, seeds=20)
        ok = r.passed and h.passed and lt["beat_share"] >= 0.9 and lh["beat_share"] >= 0.9
        lines += [f"{r.name}", "  tuning  " + r.line(), "  holdout " + h.line(),
                  f"  beat random twins: tuning {lt['beat_share']*100:.0f}%, holdout {lh['beat_share']*100:.0f}%  => {'PASSES ALL' if ok else 'does not pass'}"]
        out.append({"name": r.name, "tuning": to_json(r), "holdout": to_json(h), "twins_tuning": lt, "twins_holdout": lh, "passes_all": ok})
    lines += ["```", "", f"Verdict: {'PASS: ' + ', '.join(o['name'] for o in out if o['passes_all']) if any(o['passes_all'] for o in out) else 'nothing passes the real-money bar'}", "",
              "Caveats: survivorship (today's index list), short interest is a twice-monthly snapshot with no shares-outstanding,"
              " no free per-stock options put/call history, shorts pay 1%/year borrow (hard-to-borrow names cost far more)."]
    open(os.path.join(a.out, "report.md"), "w").write("\n".join(lines) + "\n")
    json.dump({"variants": n, "need_t": need_t, "tuning": [to_json(r) for r, *_ in res], "holdout": out},
              open(os.path.join(a.out, "results.json"), "w"), default=float)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
