"""Multi-strategy book study (free, no model calls). Nate 2026-12-13: "Are we limiting ourself with one Strat".

Splits the account into sleeves that each run one setup with its own rules, adds their daily equity curves,
and scores the whole book against the real-money bar (beat SPY after costs, 50+ trades, drawdown under 10%)
on the tuning years AND the holdout. Also tries regime-switched books: a setup only trades in the market
regimes where it beat the average stock on the TUNING years (so the holdout stays clean).

    python3 examples/book_study.py bars.json.gz --out book_study.json --report book_report.md
"""
import argparse
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from predictors import regimes as R  # noqa: E402
from predictors import signals as S  # noqa: E402
from predictors.signal_lab import BAR, Market, Rules, periods, simulate  # noqa: E402


def sleeves(m):
    return {
        "gap_go": (S.gap_go(m, regime=None), Rules(slots=10, hold=10, stop_pct=15)),
        "gap_go_trend": (S.gap_go(m, regime="sma200"), Rules(slots=10, hold=10, stop_pct=15)),
        "momentum": (S.momentum(m, top=10, every=21, regime="sma200"), Rules(slots=10, hold=21)),
        "dip": (S.reversal(m, regime="sma200"), Rules(slots=10, hold=5)),
        "dip_any": (S.reversal(m, regime=None), Rules(slots=10, hold=5)),
        "breakout": (S.breakout(m, regime="sma200"), Rules(slots=10, hold=10, stop_pct=15)),
        "momentum_hedged": (S.momentum(m, top=10, every=21, regime=None), Rules(slots=10, hold=21, spy_hedge=True)),
        "gap_go_hedged": (S.gap_go(m, regime=None), Rules(slots=10, hold=10, stop_pct=15, spy_hedge=True)),
        "breakout_hedged": (S.breakout(m, regime=None), Rules(slots=10, hold=10, stop_pct=15, spy_hedge=True)),
    }


BAD = {"bear", "crash", "high_vol_chop"}


def overlay(curve, capital, kind, labs, start):
    """Scale the book's exposure day by day using only what was known at the day before's close (positions
    are resized at the open; the rest sits in cash). kinds: none, vol10, vol15, regime, brake, vol15+brake,
    regime+brake. Approximation: resizing is free apart from 5 bp a day on the change in exposure."""
    eq = np.concatenate([[capital], curve])
    r = eq[1:] / eq[:-1] - 1
    out, e_prev, val, peak = [], 1.0, capital, capital
    for i in range(len(r)):
        e = 1.0
        if "vol" in kind and i >= 20:
            tgt = 0.10 if "vol10" in kind else 0.15
            v = np.std(r[i - 20:i], ddof=1) * np.sqrt(252)
            e = min(1.0, tgt / v) if v > 0 else 1.0
        if "regime" in kind and labs[start + i - 1] in BAD:
            e = 0.0
        if "brake" in kind:
            dd = 1 - val / peak
            e *= 0.0 if dd > 0.08 else 0.5 if dd > 0.05 else 1.0
            if dd > 0.08 and i >= 10 and eq[i] >= eq[i - 10]:  # re-enter after 10 days without a new fall
                e = 0.5
        val *= 1 + e * r[i] - abs(e - e_prev) * 0.0005
        e_prev = e
        peak = max(peak, val)
        out.append(val)
    return np.array(out)


OVERLAYS = ["none", "vol10", "vol15", "regime", "brake", "vol15+brake", "regime+brake", "regime+vol15"]


def regime_filter(m, labs, events, hold, start, end):
    """Regimes where these events beat the average stock (avg excess > 0, 20+ trades) between start..end."""
    by = {}
    for e in events:
        t = e.t
        if not (start <= t <= end - hold) or not labs[t]:
            continue
        entry, ex = m.O[e.sym, t + 1], m.C[e.sym, t + hold]
        if not (np.isfinite(entry) and np.isfinite(ex)):
            continue
        with np.errstate(all="ignore"):
            avg = np.nanmean(m.C[:, t + hold] / m.O[:, t + 1] - 1)
        by.setdefault(labs[t], []).append(e.side * (ex / entry - 1) - e.side * avg)
    return {k for k, v in by.items() if len(v) >= 20 and np.mean(v) > 0}


_CACHE = {}


def run_book(m, parts, start, end, capital, park, kind="none", labs=None):
    """parts: [(name, events, rules)], equal capital each. Returns a summary dict."""
    share = capital / len(parts)
    total = None
    trades = []
    for name, ev, rules in parts:
        key = (name, start, end, park, share)
        if key not in _CACHE:
            r = Rules(**{**rules.__dict__, "park": park})
            eq, tr = [], []
            simulate(m, ev, r, start, end, share, name, trades_out=tr, equity_out=eq)
            _CACHE[key] = (np.array(eq), tr)
        eq, tr = _CACHE[key]
        total = eq if total is None else total + eq
        trades += tr
    if kind != "none":
        total = overlay(total, capital, kind, labs, start)
    peak = np.maximum.accumulate(np.concatenate([[capital], total]))[1:]
    dd = float(np.max((peak - total) / peak) * 100)
    spy = capital * m.spy_C[end] / m.spy_O[start]
    final = float(total[-1])
    nets = np.array([t["net_pct"] for t in trades]) if trades else np.zeros(1)
    exc = np.array([t["excess_pct"] for t in trades]) if trades else np.zeros(1)
    why = []
    if len(trades) < BAR["min_trades"]:
        why.append("too few trades")
    if final <= spy:
        why.append("did not beat SPY")
    if dd >= BAR["max_drawdown_pct"]:
        why.append(f"drawdown {dd:.1f}%")
    return {"final": round(final), "spy": round(float(spy)), "dd": round(dd, 1), "trades": len(trades),
            "avg_pct": round(float(nets.mean()), 2), "excess_pct": round(float(exc.mean()), 2), "passed": not why, "why": why}


def frozen_check(a):
    """Re-test the frozen candidate books on years never used to pick them (before the tuning window).
    Regime filters are the frozen ones (learned on the tuning years). Also runs each book on 10 random twins
    (same days, random liquid stocks) as the luck/survivorship baseline."""
    from predictors.signal_lab import random_twin
    fz = json.loads(Path(a.frozen).read_text())
    m = Market.load(a.bars)
    labs = R.label_series(m.spy_C)
    start = 260
    end = max(i for i, d in enumerate(m.dates) if d < a.before)
    sl = sleeves(m)
    pool = {k: v for k, v in sl.items()}
    for k, allowed in fz["regimes_allowed"].items():
        ev, rules = sl[k.split("@")[0]]
        pool[k] = ([e for e in ev if labs[e.t] in set(allowed)], rules)
    rows = []
    for c in fz["candidates"]:
        names = c["book"].split("+")
        park = None if c["park"] == "cash" else c["park"]
        res = run_book(m, [(n, *pool[n]) for n in names], start, end, a.capital, park, c["overlay"], labs)
        twins = []
        for seed in range(10):
            parts = [(f"{n}#twin{seed}", random_twin(m, pool[n][0], seed), pool[n][1]) for n in names]
            twins.append(run_book(m, parts, start, end, a.capital, park, c["overlay"], labs)["final"])
        res["twin_beat_share"] = float(np.mean([res["final"] > x for x in twins]))
        res["twin_median"] = float(np.median(twins))
        rows.append({**c, "old_years": res})
    out = {"window": f"{m.dates[start]}..{m.dates[end]}", "rows": rows}
    Path(a.out).write_text(json.dumps(out, indent=1))
    L = [f"# Frozen books on years never used to pick them ({out['window']})", "",
         "| book | idle | overlay | old years $ vs SPY, DD, trades | beat random twins |", "|---|---|---|---|---|"]
    for r in rows:
        o = r["old_years"]
        L.append(f"| {r['book']} | {r['park']} | {r['overlay']} | {'PASS' if o['passed'] else 'fail'} ${o['final']:,} vs "
                 f"${o['spy']:,}, DD {o['dd']}%, {o['trades']} | {o['twin_beat_share']*100:.0f}% |")
    Path(a.report).write_text("\n".join(L) + "\n")
    print("\n".join(L))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("bars")
    ap.add_argument("--capital", type=float, default=12000.0)
    ap.add_argument("--out", default="book_study.json")
    ap.add_argument("--report", default="book_report.md")
    ap.add_argument("--frozen", help="research/book_candidates.json: only re-test these books, on --before years")
    ap.add_argument("--before", default="2022-10-14", help="with --frozen: test window ends the day before this")
    a = ap.parse_args(argv)
    if a.frozen:
        return frozen_check(a)
    m = Market.load(a.bars)
    labs = R.label_series(m.spy_C)
    ds, de, hs, he = periods(m)
    sl = sleeves(m)
    gated = {}
    for name, (ev, rules) in sl.items():
        ok = regime_filter(m, labs, ev, rules.hold, ds, de)  # learned on tuning years only
        gated[name + "@regime"] = ([e for e in ev if labs[e.t] in ok], rules, sorted(ok))
    pool = {k: (v[0], v[1]) for k, v in sl.items()}
    pool.update({k: (v[0], v[1]) for k, v in gated.items()})
    names = list(pool)
    results = []
    combos = [(n,) for n in names]
    for k in (2, 3):
        combos += [c for c in itertools.combinations(names, k)
                   if len({x.split("@")[0].split("_")[0] for x in c}) == k]
    # the slow part is the sleeve simulations; cache equity per (sleeve, window, park)  # different setups only
    for combo in combos:
        for park in (None, "spy_trend"):
            for kind in OVERLAYS:
                parts = [(n, *pool[n]) for n in combo]
                dev = run_book(m, parts, ds, de, a.capital, park, kind, labs)
                results.append({"book": "+".join(combo), "park": park or "cash", "overlay": kind, "dev": dev})
    # holdout only for books that passed tuning (scored once)
    for r in results:
        if r["dev"]["passed"]:
            parts = [(n, *pool[n]) for n in r["book"].split("+")]
            r["holdout"] = run_book(m, parts, hs, he, a.capital, None if r["park"] == "cash" else r["park"],
                                    r["overlay"], labs)
    results.sort(key=lambda r: (-int(r["dev"]["passed"]), -(r["dev"]["final"] - r["dev"]["spy"])))
    out = {"tuning": f"{m.dates[ds]}..{m.dates[de]}", "holdout": f"{m.dates[hs]}..{m.dates[he]}",
           "regimes_allowed": {k: v[2] for k, v in gated.items()}, "results": results}
    Path(a.out).write_text(json.dumps(out, indent=1))
    L = [f"# Multi-strategy books (tuning {out['tuning']}, holdout {out['holdout']})", "",
         f"{len(results)} books tried; {sum(r['dev']['passed'] for r in results)} passed tuning; "
         f"{sum(bool(r.get('holdout', {}).get('passed')) for r in results)} passed holdout too.", "",
         "Regimes each setup is allowed in (learned on tuning only):", ""]
    L += [f"- {k}: {', '.join(v[2]) or 'none'}" for k, v in gated.items()]
    L += ["", "| book | idle | overlay | tuning $ vs SPY, DD, trades | holdout $ vs SPY, DD, trades |", "|---|---|---|---|---|"]
    for r in results[:40]:
        d, h = r["dev"], r.get("holdout")
        hs_ = f"{'PASS' if h['passed'] else 'fail'} ${h['final']:,} vs ${h['spy']:,}, DD {h['dd']}%, {h['trades']}" if h else "-"
        L.append(f"| {r['book']} | {r['park']} | {r['overlay']} | {'PASS' if d['passed'] else 'fail'} ${d['final']:,} vs ${d['spy']:,}, "
                 f"DD {d['dd']}%, {d['trades']} | {hs_} |")
    Path(a.report).write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
