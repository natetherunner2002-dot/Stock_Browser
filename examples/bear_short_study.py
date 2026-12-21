"""Bear-market shorting study (free, no model calls, no orders). Nate, 2026-12-21: "I want to use the bear market
as an advantage too, can we start them shorting too".

Looks ONLY at days predictors.regimes labels bad (bear, crash), 2017-2026, which the earlier short tests
(claude/rule-judgment short_study.py) did not do over the 2018, 2020 and 2022 declines.

  1. Short the S&P 500 (what an inverse fund such as SH does): enter at the next open, hold H sessions, stop.
     Also "ride it": stay short for as long as the label stays bad.
  2. Short single stocks: gap-down, breakdown to a 52-week low, fade a run-up, last year's losers.
Every rule is scored on both halves of the history and on each big decline. Costs: 0.10% a round trip, 1%/yr.

    python3 examples/bear_short_study.py bars_10y.json.gz --report research/bear_shorts_2026-12-21.md
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from predictors import regimes as R  # noqa: E402
from predictors.signal_lab import Market, lag, ret, rolling_max, rolling_mean  # noqa: E402

COST, BORROW_DAY = 0.10, 1.0 / 252
SPLIT = "2021-07-01"
DECLINES = [("late 2018", "2018-10-01", "2019-01-31"), ("covid 2020", "2020-02-20", "2020-05-31"),
            ("2022", "2022-01-03", "2022-12-30"), ("2025", "2025-03-01", "2025-05-31"),
            ("now (Nov-Dec 2026)", "2026-11-01", "2026-12-31")]


def short_trade(O, H, C, t, hold, stop):
    """Short at t+1's open, cover at the close of the hold-th session or at the stop. % after costs, or None."""
    if t + hold >= len(C) or not np.isfinite(O[t + 1]) or O[t + 1] <= 0:
        return None
    entry = O[t + 1]
    level = entry * (1 + stop / 100) if stop else np.inf
    for d in range(t + 1, t + hold + 1):
        if np.isfinite(H[d]) and H[d] >= level:
            px = level if d == t + 1 else max(level, O[d])
            return (1 - px / entry) * 100 - COST - BORROW_DAY * (d - t)
    if not np.isfinite(C[t + hold]):
        return None
    return (1 - C[t + hold] / entry) * 100 - COST - BORROW_DAY * hold


def summary(rows, dates):
    """rows: [(t, pct)]. t-stat uses one number per day, so many stocks on one day count once."""
    if not rows:
        return {"n": 0}
    ts = np.array([r[0] for r in rows]); x = np.array([r[1] for r in rows])
    daily = np.array([x[ts == t].mean() for t in np.unique(ts)])
    early = np.array([dates[t] < SPLIT for t in ts])
    m = lambda a: float(a.mean()) if len(a) else float("nan")
    tstat = float(daily.mean() / (daily.std(ddof=1) / np.sqrt(len(daily)))) if len(daily) > 2 else 0.0
    return {"n": len(x), "days": len(daily), "avg": m(x), "win": float((x > 0).mean() * 100), "worst": float(x.min()),
            "early": m(x[early]), "late": m(x[~early]), "t": tstat, "n_early": int(early.sum())}


def stock_masks(m):
    prev = lag(m.C, 1)
    advol = rolling_mean(m.C * m.V, 20)
    vr = m.V / lag(rolling_mean(m.V, 20), 1)
    liquid = advol >= 20e6
    lo = -rolling_max(-m.C, 252)
    r5 = ret(m.C, 5)
    mom = lag(m.C, 21) / lag(m.C, 252) - 1
    top = np.full(m.C.shape, False); losers = top.copy()
    for t in range(260, m.C.shape[1]):
        ok = liquid[:, t] & np.isfinite(r5[:, t])
        if ok.sum() > 50:
            top[:, t] = ok & (r5[:, t] >= np.quantile(r5[ok, t], 0.95))
        ok = liquid[:, t] & np.isfinite(mom[:, t])
        if ok.sum() > 50:
            losers[:, t] = ok & (mom[:, t] <= np.quantile(mom[ok, t], 0.02))
    return {"gap down 4% on volume": liquid & (m.O / prev - 1 <= -0.04) & (m.C <= m.O) & (vr >= 2.5),
            "new 52-week low": liquid & (m.C < lag(lo, 1)) & (vr >= 1.5) & (m.C < rolling_mean(m.C, 50)),
            "fade a 5-day run-up": top, "last year's losers": losers}


def ride(m, bad, start):
    """Short SPY from the open after the label turns bad to the open after it clears. Returns [(t, pct)]."""
    out, t, T = [], start, len(bad)
    while t < T - 1:
        if bad[t]:
            e = t
            while e < T - 1 and bad[e]:
                e += 1
            if e < T - 1:
                out.append((t, (1 - m.spy_O[e + 1] / m.spy_O[t + 1]) * 100 - COST - BORROW_DAY * (e - t)))
            else:
                out.append((t, (1 - m.spy_C[-1] / m.spy_O[t + 1]) * 100 - COST - BORROW_DAY * (e - t)))
            t = e
        t += 1
    return out


def book(m, bad, start, share):
    """SPY core, with `share` of the book moved into an inverse fund while the label is bad (daily -1x, 0.9%/yr)."""
    eq, peak, dd, on = 1.0, 1.0, 0.0, False
    for t in range(start + 1, len(m.spy_C)):
        r = m.spy_C[t] / m.spy_C[t - 1] - 1
        want = bool(bad[t - 1])
        w = share if want else 0.0
        eq *= 1 + (1 - w) * r + w * (-r - 0.009 / 252) - (0.001 * share if want != on else 0)
        on = want
        peak = max(peak, eq); dd = max(dd, 1 - eq / peak)
    return (eq - 1) * 100, dd * 100


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("bars"); ap.add_argument("--report", default="bear_shorts.md")
    a = ap.parse_args(argv)
    m = Market.load(a.bars)
    labs = R.label_series(m.spy_C)
    start = next(i for i, x in enumerate(labs) if x)
    sma200 = rolling_mean(m.spy_C, 200)
    r3 = ret(m.spy_C, 3)
    is_ = lambda *names: np.array([x in names for x in labs])
    whens = {"bear": is_("bear"), "crash": is_("crash"), "bear or crash": is_("bear", "crash"),
             "bear, after a 3-day bounce of 2%+": is_("bear") & (np.nan_to_num(r3) >= 0.02),
             "bear, after a 3-day drop of 2%+": is_("bear") & (np.nan_to_num(r3) <= -0.02),
             "any day S&P is under its 200-day average": np.nan_to_num(m.spy_C / sma200, nan=9) < 1}
    rows = []
    for when, mask in whens.items():
        for hold in (1, 3, 5, 10, 20):
            for stop in (None, 5):
                r = [(t, v) for t in np.nonzero(mask)[0] if (v := short_trade(m.spy_O, m.spy_H, m.spy_C, t, hold, stop)) is not None]
                rows.append(("short S&P 500", when, hold, stop, summary(r, m.dates), r))
    masks = stock_masks(m)
    for name, mk in masks.items():
        for when in ("bear", "crash", "bear or crash"):
            sel = mk & whens[when][None, :]
            ss, tt = np.nonzero(sel)
            for hold in (1, 3, 5, 10):
                for stop in (None, 5, 10):
                    r = [(t, v) for s, t in zip(ss, tt) if (v := short_trade(m.O[s], m.H[s], m.C[s], t, hold, stop)) is not None]
                    rows.append((name, when, hold, stop, summary(r, m.dates), r))
    good = [x for x in rows if x[4]["n"] >= 50 and x[4]["early"] > 0 and x[4]["late"] > 0]
    strong = [x for x in good if x[4]["t"] >= np.sqrt(2 * np.log(len(rows)))]
    f = lambda x: (f"| {x[0]} | {x[1]} | {x[2]} | {x[3] or 'none'} | {x[4]['n']} | {x[4]['avg']:+.2f}% | {x[4]['win']:.0f}% | "
                   f"{x[4]['early']:+.2f}% | {x[4]['late']:+.2f}% | {x[4]['worst']:+.0f}% | {x[4]['t']:+.1f} |")
    head = ["| short | when | sessions held | stop % | trades | avg/trade | wins | to mid-2021 | since | worst | t |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    L = [f"# Shorting in bear markets ({m.dates[start]} to {m.dates[-1]})", "",
         f"{len(rows)} rules. Made money on average in both halves: {len(good)}. Beyond luck for this many tries "
         f"(t of {np.sqrt(2 * np.log(len(rows))):.1f}+): {len(strong)}. Overlapping holds inflate t.", "",
         "## Best rules that made money in both halves", ""] + head
    L += [f(x) for x in sorted(good, key=lambda x: -x[4]["t"])[:15]]
    L += ["", "## Short the S&P 500 (all, 5% stop)", ""] + head + [f(x) for x in rows if x[0] == "short S&P 500" and x[3]]
    L += ["", "## Single stocks (5% and 10% stops, bear or crash)", ""] + head
    L += [f(x) for x in rows if x[0] != "short S&P 500" and x[3] and x[1] == "bear or crash"]
    L += ["", "## As the agents trade it", "",
          "New 52-week low on 1.5x volume, bear days only, one session, 5% stop, at most $150 a share, the two busiest "
          "a day. Chosen after seeing the tables above, so expect live results to be no better than this.", ""] + head
    low, vr = masks["new 52-week low"] & (m.C <= 150), m.V / lag(rolling_mean(m.V, 20), 1)
    picks = [(t, s) for t in np.nonzero(whens["bear"])[0]
             for s in sorted(np.nonzero(low[:, t])[0], key=lambda s: -vr[s, t])[:2]]
    r = [(t, v) for t, s in picks if (v := short_trade(m.O[s], m.H[s], m.C[s], t, 1, 5)) is not None]
    L.append(f(("new 52-week low, 2 a day", "bear", 1, 5, summary(r, m.dates))))
    L += ["", "Caveat: the stock list is today's index members, so companies that fell out of the index are missing. "
          "That makes shorting look somewhat worse than it was."]
    L += ["", "## Ride it: short the S&P 500 for as long as the label stays bad", "",
          "| label | stretches | total % (sum) | winners |", "|---|---|---|---|"]
    for w in ("bear", "bear or crash"):
        r = ride(m, whens[w], start)
        L.append(f"| {w} | {len(r)} | {sum(v for _, v in r):+.1f}% | {sum(v > 0 for _, v in r)} |")
    L += ["", "| decline | S&P over it | riding the short, stretches starting in it |", "|---|---|---|"]
    r = ride(m, whens["bear or crash"], start)
    for n, d0, d1 in DECLINES:
        ix = [i for i, d in enumerate(m.dates) if d0 <= d <= d1]
        if ix:
            hit = [v for t, v in r if ix[0] <= t <= ix[-1]]
            L.append(f"| {n} | {(m.spy_C[ix[-1]] / m.spy_C[ix[0]] - 1) * 100:+.1f}% | {sum(hit):+.1f}% ({len(hit)}) |")
    L += ["", "## The whole book: S&P 500 core, part moved to an inverse fund while bear or crash", "",
          "| share moved | total return | worst drop |", "|---|---|---|"]
    for sh in (0, 0.1, 0.25, 0.5):
        g, dd = book(m, whens["bear or crash"], start, sh)
        L.append(f"| {sh:.0%} | {g:+.0f}% | {dd:.1f}% |")
    Path(a.report).write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
