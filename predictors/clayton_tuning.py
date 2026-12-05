"""Walk-forward tuning test for Clayton's price targets, on years of real daily closes. Free, no network.

Every sample is one stock on one decision day: the forecaster sees only the closes up to and
including that day (and SPY's closes up to that day), and is scored on the next session's close.
Nothing after the decision close is ever passed in, so there is no lookahead.

The decision days are split by date:
    development  the older two thirds: every setting (shrink factor, fitted weights, abstain
                 threshold, volatility estimator) is chosen here
    holdout      the newest third: untouched until the end, reported once

Scores (all as % of the decision-day price, like the report card's Magnitude metric):
    MAE          average miss of the price target
    vs no-change how much lower that miss is than always predicting "no change"
    hit rate     right direction, on the days the method called a direction
"""
import gzip
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor

from . import clayton_stats as cs
from . import clayton_v1 as v1

MIN_DAYS = 260          # a year of closes before the first decision day (for the 250-day features)
BENCH = "SPY"


# ------------------------------------------------------------------ data

def load(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as f:
        d = json.load(f)
    return d["closes"], d.get("feed")


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _sd(xs):
    return cs._sd(xs)


def features(closes, spy):
    """Everything a forecaster may use, from closes up to the decision day only (oldest first)."""
    f = cs.model_features(closes, spy)
    st = v1.analyze(closes[-60:])                 # Clayton version 1 as he ran: 60 closes
    f.update(v1_mu=st["expected_return_pct"], v1_raw=v1.raw_forecast(closes[-60:]), v1_action=v1.v1_action(st))
    return f


def _symbol_samples(args):
    sym, bars, spy_bars, stride, offset = args
    dates = [d for d, _ in bars]
    closes = [c for _, c in bars]
    spy_dates = [d for d, _ in spy_bars]
    spy_closes = [c for _, c in spy_bars]
    out, j = [], 0
    for i in range(MIN_DAYS + offset % stride, len(closes) - 1, stride):
        while j < len(spy_dates) and spy_dates[j] <= dates[i]:
            j += 1
        hist = closes[:i + 1]
        f = features(hist, spy_closes[max(0, j - 260):j])
        f.update(sym=sym, date=dates[i], actual=(closes[i + 1] / closes[i] - 1) * 100)
        out.append(f)
    return out


def build_samples(closes_by_sym, stride=5, workers=None):
    spy = closes_by_sym.get(BENCH, [])
    jobs = [(s, b, spy, stride, k) for k, (s, b) in enumerate(sorted(closes_by_sym.items()))
            if s != BENCH and len(b) > MIN_DAYS + 2]
    with ProcessPoolExecutor(max_workers=workers or os.cpu_count()) as ex:
        return [x for chunk in ex.map(_symbol_samples, jobs, chunksize=4) for x in chunk]


def split(samples, frac=2 / 3):
    dates = sorted({s["date"] for s in samples})
    cut = dates[int(len(dates) * frac)]
    # drop the last development day so no development target lands in the holdout
    dev = [s for s in samples if s["date"] < cut and s["date"] != dates[int(len(dates) * frac) - 1]]
    hold = [s for s in samples if s["date"] >= cut]
    return dev, hold, cut


# ------------------------------------------------------------------ models (each returns % expected return)

RIDGE_FEATURES = ["r1", "m5", "m20", "m60", "m250", "trend", "spy_r1", "spy_m5"]


def _solve(a, b):
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        if abs(m[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c:
                k = m[r][c] / m[c][c]
                m[r] = [x - k * y for x, y in zip(m[r], m[c])]
    return [m[i][n] / m[i][i] if abs(m[i][i]) > 1e-12 else 0.0 for i in range(n)]


def _x(s):
    v = max(s["sd60"], 0.05)
    return [1.0] + [s[k] / v for k in RIDGE_FEATURES]


def fit_lad(samples, ridge=50.0, iters=25):
    """Pooled least-absolute-deviation regression of next-day return / volatility on scaled features
    (iteratively reweighted least squares with a ridge penalty). Returns the weights."""
    xs = [_x(s) for s in samples]
    ys = [max(-6.0, min(6.0, s["actual"] / max(s["sd60"], 0.05))) for s in samples]
    k = len(xs[0])
    w = [1.0] * len(xs)
    beta = [0.0] * k
    for _ in range(iters):
        a = [[0.0] * k for _ in range(k)]
        b = [0.0] * k
        for x, y, wt in zip(xs, ys, w):
            for i in range(k):
                xi = x[i] * wt
                b[i] += xi * y
                ai = a[i]
                for j in range(k):
                    ai[j] += xi * x[j]
        for i in range(1, k):
            a[i][i] += ridge
        beta = _solve(a, b)
        w = [1.0 / max(abs(y - sum(bi * xi for bi, xi in zip(beta, x))), 0.05) for x, y in zip(xs, ys)]
    return beta


def lad_mu(s, beta):
    return sum(b * x for b, x in zip(beta, _x(s))) * max(s["sd60"], 0.05)


# ------------------------------------------------------------------ scoring

def score(samples, mu_fn):
    errs, base, hits, calls = [], [], 0, 0
    for s in samples:
        mu = mu_fn(s)
        a = s["actual"]
        errs.append(abs(a - mu))
        base.append(abs(a))
        if abs(mu) > 1e-9 and a != 0:
            calls += 1
            hits += (mu > 0) == (a > 0)
    mae, mb = _mean(errs), _mean(base)
    errs.sort()
    return {"n": len(samples), "mae": mae, "median": errs[len(errs) // 2] if errs else 0.0,
            "vs_zero_pct": (mb - mae) / mb * 100 if mb else 0.0,
            "hit": hits / calls if calls else None, "calls": calls}


def best_k(samples, mu_fn, grid=(0, .05, .1, .15, .2, .25, .3, .4, .5, .6, .8, 1.0)):
    return min(grid, key=lambda k: score(samples, lambda s: k * mu_fn(s))["mae"])


Z_GRID = (0.0, 0.05, 0.08, 0.1, 0.11, 0.12, 0.13, 0.15, 0.2)
MIN_CALL_SHARE = 0.05   # a call threshold must leave calls on at least 5% of days


def abstain_table(samples, mu_fn, vol_key, thresholds=Z_GRID):
    """Direction hit rate on the days a call is made, for each |mu|/vol threshold."""
    rows = []
    for z in thresholds:
        sel = [s for s in samples if abs(mu_fn(s)) > 1e-9 and abs(mu_fn(s)) / max(_vol(s, vol_key), 0.05) > z
               and s["actual"] != 0]
        hit = _mean([(mu_fn(s) > 0) == (s["actual"] > 0) for s in sel]) if sel else None
        up = _mean([s["actual"] > 0 for s in sel]) if sel else None
        rows.append({"z": z, "calls": len(sel), "share": len(sel) / len(samples) if samples else 0,
                     "hit": hit, "base_up": up})
    return rows


def v1_trade_hits(samples):
    sel = [s for s in samples if s["v1_action"] in ("buy", "sell") and s["actual"] != 0]
    hit = _mean([(s["v1_action"] == "buy") == (s["actual"] > 0) for s in sel]) if sel else None
    return {"calls": len(sel), "hit": hit}


def vol_scores(samples, keys=("sd20", "sd60", "sd250", "ewma", "blend")):
    """Gaussian log score (higher is better) and 50%/80% range coverage for each volatility estimate."""
    out = {}
    for k in keys:
        nll, c50, c80 = 0.0, 0, 0
        for s in samples:
            sd = max(_vol(s, k), 0.05)
            z = s["actual"] / sd
            nll += 0.5 * z * z + math.log(sd)
            c50 += abs(z) <= 0.674
            c80 += abs(z) <= 1.2816
        n = len(samples) or 1
        out[k] = {"nll": nll / n, "cover50": c50 / n, "cover80": c80 / n}
    return out


def _vol(s, k):
    return cs.model_volatility(s) if k == "blend" else s[k]


# ------------------------------------------------------------------ the whole test

def run(samples, log=print):
    dev, hold, cut = split(samples)
    log(f"{len(samples)} samples from {len({s['sym'] for s in samples})} stocks; development before {cut} "
        f"({len(dev)}), holdout from {cut} ({len(hold)}).")
    k_raw = best_k(dev, lambda s: s["v1_raw"])
    k_rev = best_k(dev, lambda s: -s["r1"], grid=(0, .01, .02, .03, .05, .08, .1, .15))
    k_drift = best_k(dev, lambda s: s["m250"])
    k_const = best_k(dev, lambda s: 1.0, grid=(0, .01, .02, .03, .04, .05, .06, .08, .1))
    beta = fit_lad(dev)
    k_lad = best_k(dev, lambda s: lad_mu(s, beta))
    models = {
        "No change (baseline)": lambda s: 0.0,
        f"Always up {k_const:g}% (market drift)": lambda s: k_const,
        "Clayton v1, before (60 closes, trust gate)": lambda s: s["v1_mu"],
        "v1 raw signals, no gate": lambda s: s["v1_raw"],
        f"v1 raw signals x {k_raw:g} (shrunk)": lambda s: k_raw * s["v1_raw"],
        f"1-year average return x {k_drift:g}": lambda s: k_drift * s["m250"],
        f"Next-day reversal ({k_rev:g} x yesterday)": lambda s: -k_rev * s["r1"],
        "Clayton v2, after (fitted on development)": lambda s: k_lad * lad_mu(s, beta),
    }
    table = {name: {"dev": score(dev, fn), "hold": score(hold, fn)} for name, fn in models.items()}
    vols_dev, vols_hold = vol_scores(dev), vol_scores(hold)
    best_vol = min(vols_dev, key=lambda k: vols_dev[k]["nll"])
    lad_fn = lambda s: k_lad * lad_mu(s, beta)  # noqa: E731
    ab_dev = abstain_table(dev, lad_fn, best_vol)
    ok = [r for r in ab_dev if r["share"] >= MIN_CALL_SHARE and r["z"] > 0 and r["hit"] is not None]
    z_call = max(ok, key=lambda r: r["hit"])["z"] if ok else 0.0
    ab_hold = abstain_table(hold, lad_fn, best_vol)
    v2 = table["Clayton v2, after (fitted on development)"]["hold"]
    zh = next(r for r in ab_hold if r["z"] == z_call)
    model = {
        "version": 2,
        "fitted": f"{min(s['date'] for s in dev)} to {max(s['date'] for s in dev)} (development), "
                  f"{len({s['sym'] for s in dev})} stocks",
        "features": RIDGE_FEATURES, "weights": dict(zip(["intercept"] + RIDGE_FEATURES, [b * k_lad for b in beta])),
        "volatility": best_vol, "z_call": z_call,
        "holdout": {"from": cut, "to": max(s["date"] for s in hold), "stock_days": v2["n"],
                    "mae_pct": round(v2["mae"], 3), "no_change_mae_pct": round(_mean([abs(s["actual"]) for s in hold]), 3),
                    "vs_no_change_pct": round(v2["vs_zero_pct"], 2), "calls": zh["calls"],
                    "call_hit_rate": round(zh["hit"], 3) if zh["hit"] is not None else 0.5},
    }
    return {
        "model": model,
        "cut": cut, "n_dev": len(dev), "n_hold": len(hold), "stocks": len({s["sym"] for s in samples}),
        "first": min(s["date"] for s in samples), "last": max(s["date"] for s in samples),
        "params": {"k_const": k_const, "k_raw": k_raw, "k_rev": k_rev, "k_drift": k_drift, "k_lad": k_lad, "lad_beta": beta,
                   "lad_features": ["intercept"] + RIDGE_FEATURES, "best_vol": best_vol},
        "models": table,
        "vol": {"dev": vols_dev, "hold": vols_hold},
        "abstain_v1": {"dev": v1_trade_hits(dev), "hold": v1_trade_hits(hold)},
        "abstain_lad": {"dev": ab_dev, "hold": ab_hold},
        "abstain_raw": {"dev": abstain_table(dev, lambda s: s["v1_raw"], best_vol),
                        "hold": abstain_table(hold, lambda s: s["v1_raw"], best_vol)},
    }


def _f(x, p=3):
    return "n/a" if x is None else f"{x:.{p}f}"


def report(res, feed=None):
    L = [f"# Clayton tuning: walk-forward test on real closes",
         "",
         f"{res['stocks']} stocks (S&P 500 + Nasdaq-100), decision days {res['first']} to {res['last']}"
         + (f", Alpaca {feed} feed" if feed else "") + ".",
         f"Development (settings chosen here): before {res['cut']}, {res['n_dev']} stock-days. "
         f"Holdout (untouched until scored): from {res['cut']}, {res['n_hold']} stock-days.",
         "",
         "## Price target miss (% of price, next close)",
         "",
         "| Forecast | Holdout MAE | vs no-change | Median miss | Direction right (calls) | Dev MAE | Dev vs no-change |",
         "|---|---|---|---|---|---|---|"]
    for name, r in res["models"].items():
        h, d = r["hold"], r["dev"]
        hit = f"{h['hit'] * 100:.1f}% ({h['calls']})" if h["hit"] is not None else "no calls"
        L.append(f"| {name} | {h['mae']:.3f}% | {h['vs_zero_pct']:+.2f}% | {h['median']:.3f}% | {hit} | "
                 f"{d['mae']:.3f}% | {d['vs_zero_pct']:+.2f}% |")
    L += ["", "## Range (volatility estimate)", "",
          "A good estimate covers about 50% and 80% of next-day moves with its 50%/80% ranges; lower log score is better.",
          "", "| Estimate | Holdout log score | 50% range covers | 80% range covers | Dev log score |", "|---|---|---|---|---|"]
    for k, v in res["vol"]["hold"].items():
        L.append(f"| {k} | {v['nll']:.3f} | {v['cover50'] * 100:.1f}% | {v['cover80'] * 100:.1f}% | "
                 f"{res['vol']['dev'][k]['nll']:.3f} |")
    a = res["abstain_v1"]
    L += ["", "## When to call a direction", "",
          f"Clayton v1 called buy/sell on {a['hold']['calls']} holdout stock-days, right {_f(a['hold']['hit'] and a['hold']['hit'] * 100, 1)}% "
          f"(dev: {a['dev']['calls']} calls, {_f(a['dev']['hit'] and a['dev']['hit'] * 100, 1)}%).", ""]
    L.append(f"Clayton v2 calls when |expected| / volatility >= {res['model']['z_call']:g} (the development "
             f"threshold with the best hit rate that still calls at least {MIN_CALL_SHARE:.0%} of days).")
    L.append("")
    for label, key in (("Clayton v2", "abstain_lad"), ("v1 raw signals", "abstain_raw")):
        L += [f"{label}: call only when |expected| / volatility > z", "",
              "| z | Holdout calls | share of days | right | share of those days that went up | Dev calls | Dev right |",
              "|---|---|---|---|---|---|---|"]
        for h, d in zip(res[key]["hold"], res[key]["dev"]):
            L.append(f"| {h['z']:g} | {h['calls']} | {h['share'] * 100:.1f}% | {_f(h['hit'] and h['hit'] * 100, 1)}% | "
                     f"{_f(h['base_up'] and h['base_up'] * 100, 1)}% | {d['calls']} | {_f(d['hit'] and d['hit'] * 100, 1)}% |")
        L.append("")
    p = res["params"]
    L += ["## Settings chosen on development data", "", "```", json.dumps(p, indent=1), "```",
          "", "## Saved model (predictors/data/clayton_model.json)", "", "```", json.dumps(res["model"], indent=1), "```"]
    return "\n".join(L)
