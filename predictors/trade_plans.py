"""Two ideas from the "Grok desk" reel (2026-12-09), tested on the signal lab's bars, leak-free:

1. A "wait" answer. Instead of yes/no on the day a setup shows up, the desk can say "wait" and re-check the
   setup at the next one or two closes. It buys (next open) only once the stock confirms; otherwise it skips.
   Two uses are tested:
     wait_confirm   every setup waits for follow-through before buying (wait instead of yes)
     near_miss      setups the rule would skip because they just miss (smaller gap, lighter volume, red close)
                    get a "wait" instead of a "no", and are bought if they confirm (wait instead of no)

2. Chart-based entry and exit prices. A plan made at the signal day's close names an entry (market, or a
   limit at a chart level that stays open for a day or two), a stop (below the signal day's low, or a few
   ATRs) and a target (an ATR multiple, a multiple of the risk, or the 52-week high as resistance).

No network, no model calls. Fills: a limit buy fills at min(open, limit) on the first day the low reaches it.
Stops fill at min(open, stop). Targets fill at max(open, target), and never on the fill day itself; when a
stop and a target are both touched on the same day the stop wins. Both of those are the pessimistic choice.
"""
from __future__ import annotations

import math

import numpy as np

from .signal_lab import BAR, Event, Market, Result, Rules, lag, random_twin, rolling_mean, simulate
from . import signals as S


# ------------------------------------------------------------------------------------------------- helpers
def atr(m: Market, n=14):
    if getattr(m, "_atr", None) is not None and n == 14:
        return m._atr
    pc = lag(m.C, 1)
    tr = np.fmax(m.H - m.L, np.fmax(np.abs(m.H - pc), np.abs(m.L - pc)))
    a = rolling_mean(tr, n)
    if n == 14:
        m._atr = a
    return a


def gap_go_near_miss(m, regime=None):
    """Gap-ups the gap-and-go rule skips but only just: gap 2-4% on heavy volume, a 4%+ gap on 1.5-2.5x volume,
    or a 4%+ heavy-volume gap that closed a little red (no more than 1% under the open)."""
    f = S._features(m)
    g, v, liq = f["gap"], f["vratio"], f["advol20"] >= 20e6
    full = (g >= 0.04) & (m.C >= m.O) & (v >= 2.5)
    near = ((g >= 0.02) & (g < 0.04) & (m.C >= m.O) & (v >= 2.5)) \
        | ((g >= 0.04) & (m.C >= m.O) & (v >= 1.5) & (v < 2.5)) \
        | ((g >= 0.04) & (m.C < m.O) & (m.C >= m.O * 0.99) & (v >= 2.5))
    mask = np.nan_to_num(near & liq & ~full, nan=0).astype(bool)
    out = []
    for s, t in zip(*np.nonzero(mask)):
        if t < 260 or (regime and not S.regime_ok(m, t, regime)):
            continue
        out.append(Event(int(t), int(s), +1, float(g[s, t]), {"setup": "gap_go_near"}))
    return out


# --------------------------------------------------------------------------------------------- 1) "wait"
def confirm_ok(m, s, t0, t, how):
    """At day t's close, has the setup found on day t0 confirmed?"""
    c = m.C[s, t]
    if not np.isfinite(c):
        return False
    if how == "close_up":          # closed above the signal day's close
        return c > m.C[s, t0]
    if how == "above_high":        # closed above the signal day's high
        return c > m.H[s, t0]
    if how == "held_gap":          # never gave back the gap (stayed above the prior close) and closed green
        return m.L[s, t] > m.C[s, t0 - 1] and c >= m.O[s, t]
    raise ValueError(how)


def wait_events(m, events, how="close_up", days=2):
    """'Wait' instead of 'yes': each setup is re-checked at the next `days` closes and bought on the first
    one that confirms (the decision day becomes that day). Never confirmed: skipped."""
    out = []
    T = len(m.dates)
    for e in events:
        for k in range(1, days + 1):
            t = e.t + k
            if t >= T:
                break
            if confirm_ok(m, e.sym, e.t, t, how):
                out.append(Event(t, e.sym, e.side, e.score, {**e.info, "waited": k}))
                break
    return out


# ------------------------------------------------------------------------------------ 2) entry/exit plans
ENTRIES = {
    "market": None,                    # next open, as today
    "limit_close": ("close", 0.0),     # limit at the signal day's close
    "limit_half_atr": ("close", 0.5),  # close - 0.5 ATR
    "limit_mid": ("mid", 0.0),         # the middle of the signal day's range
    "limit_gapfill": ("prev_close", 0.0),  # back to where the gap started (support)
}
STOPS = {
    "none": None,
    "pct15": ("pct", 15.0),            # what Taylor uses now for setups (PR 31)
    "day_low": ("day_low", 0.25),      # under the signal day's low (support), 0.25 ATR of room
    "atr2": ("atr", 2.0),
    "atr3": ("atr", 3.0),
}
TARGETS = {
    "none": None,
    "atr3": ("atr", 3.0),
    "atr5": ("atr", 5.0),
    "r2": ("r", 2.0),                  # twice the risk (entry - stop)
    "r3": ("r", 3.0),
    "hi52": ("hi52", 0.0),             # the 52-week high as resistance (only when it sits above the entry)
}


def make_plan(m, s, t, entry="market", stop="pct15", target="none", valid=2):
    """Prices named at day t's close from bars up to t only. Returns (limit or None, valid days, stop_px or
    None, target_px or None, ref price used for % stops on market orders)."""
    a = atr(m)[s, t]
    c, h, l = m.C[s, t], m.H[s, t], m.L[s, t]
    if not (np.isfinite(a) and np.isfinite(c)):
        return None
    e = ENTRIES[entry]
    if e is None:
        ref, limit = c, None
    else:
        base = {"close": c, "mid": (h + l) / 2, "prev_close": m.C[s, t - 1]}[e[0]]
        limit = base - e[1] * a
        if not np.isfinite(limit) or limit <= 0:
            return None
        ref = limit
    sp = STOPS[stop]
    if sp is None:
        stop_px = None
    elif sp[0] == "pct":
        stop_px = ("pct", sp[1])               # resolved against the actual fill
    elif sp[0] == "day_low":
        stop_px = l - sp[1] * a
    else:
        stop_px = ref - sp[1] * a
    tg = TARGETS[target]
    if tg is None:
        tgt = None
    elif tg[0] == "atr":
        tgt = ref + tg[1] * a
    elif tg[0] == "r":
        if stop_px is None:
            return None
        risk = ref * sp[1] / 100 if isinstance(stop_px, tuple) else ref - stop_px
        tgt = ref + tg[1] * risk
    else:
        f = S._features(m)
        hi = f["hi252"][s, t - 1] if t > 0 else np.nan
        tgt = hi if np.isfinite(hi) and hi > ref * 1.01 else None
    return {"limit": limit, "valid": valid if limit is not None else 1, "stop": stop_px, "target": tgt}


def planned(m, events, **plan_kw):
    out = []
    for e in events:
        p = make_plan(m, e.sym, e.t, **plan_kw)
        if p is None:
            continue
        out.append(Event(e.t, e.sym, e.side, e.score, {**e.info, "plan": p}))
    return out


def simulate_plans(mkt: Market, events, rules: Rules, start: int, end: int, capital=12000.0, name="plan",
                   trades_out=None):
    """Like signal_lab.simulate (same costs, slots, mark-to-market and scoring), for long events that carry
    a plan: a limit entry good for `valid` sessions, and stop/target prices. rules.hold caps the hold."""
    slip = rules.slippage_bp / 1e4
    pending = []   # [event, first day it can fill, last day]
    by_day = {}
    for e in events:
        if start - 1 <= e.t < end:
            by_day.setdefault(e.t, []).append(e)
    realized, open_pos, closed = capital, [], []
    equity, invested_days = [], 0
    peak, max_dd = capital, 0.0
    for t in range(start, end + 1):
        for e in by_day.get(t - 1, []):
            pending.append((e, t, t + e.info["plan"]["valid"] - 1))
        pending = [x for x in pending if x[2] >= t]
        # 1) fills, strongest first
        held = {p["sym"] for p in open_pos}
        eq_prev = equity[-1] if equity else capital
        keep, new = [], 0
        for e, t_first, t_last in sorted(pending, key=lambda x: -x[0].score):
            pl, i = e.info["plan"], e.sym
            o, lo = mkt.O[i, t], mkt.L[i, t]
            if e.sym in held or not np.isfinite(o) or o <= 0:
                if e.sym not in held:
                    keep.append((e, t_first, t_last))
                continue
            if pl["limit"] is None:
                fill = o
            elif lo <= pl["limit"]:
                fill = min(o, pl["limit"])
            else:
                keep.append((e, t_first, t_last))
                continue
            if len(open_pos) >= rules.slots or (rules.max_new_per_day and new >= rules.max_new_per_day):
                continue   # no room: the order is dropped
            stop = pl["stop"]
            stop_px = fill * (1 - stop[1] / 100) if isinstance(stop, tuple) else stop
            if stop_px is not None and fill <= stop_px:
                continue   # opened through the stop: cancel the plan
            if pl["target"] is not None and fill >= pl["target"]:
                continue   # already at the target: nothing left to make
            in_use = sum(q["alloc"] for q in open_pos)
            alloc = min(eq_prev / rules.slots, eq_prev - in_use)
            if alloc < 1:
                continue
            px = fill * (1 + slip)
            open_pos.append({"sym": i, "side": 1, "entry": px, "fill": fill, "shares": alloc / px, "t0": t,
                             "alloc": alloc, "stop": stop_px, "target": pl["target"],
                             "info": {k: v for k, v in e.info.items() if k != "plan"}, "waited_fill": t - t_first})
            held.add(i)
            new += 1
        pending = keep
        # 2) exits
        still = []
        for p in open_pos:
            i = p["sym"]
            o, lo, hi, c = mkt.O[i, t], mkt.L[i, t], mkt.H[i, t], mkt.C[i, t]
            exit_px, kind = None, None
            if p["stop"] is not None and np.isfinite(lo) and lo <= p["stop"]:
                exit_px, kind = (min(o, p["stop"]) if t > p["t0"] else p["stop"]), "stop"
            elif p["target"] is not None and t > p["t0"] and np.isfinite(hi) and hi >= p["target"]:
                exit_px, kind = max(o, p["target"]), "target"
            if exit_px is None and (t - p["t0"] + 1 >= rules.hold or t == end) and np.isfinite(c):
                exit_px, kind = c, "time"
            if exit_px is None:
                still.append(p)
                continue
            px = exit_px * (1 - slip)
            pnl = (px - p["entry"]) * p["shares"] - px * p["shares"] * rules.sell_fee_pct / 100
            realized += pnl
            with np.errstate(all="ignore"):
                univ = float(np.nanmean(mkt.C[:, t] / mkt.O[:, p["t0"]] - 1)) * 100
            net = pnl / p["alloc"] * 100
            closed.append({"sym": mkt.syms[i], "side": 1, "entry_day": mkt.dates[p["t0"]], "exit_day": mkt.dates[t],
                           "net_pct": net, "excess_pct": net - univ, "exit": kind, **p["info"]})
        open_pos = still
        realized -= rules.ai_cost_per_day
        mtm = realized
        for p in open_pos:
            c = mkt.C[p["sym"], t]
            mtm += ((c if np.isfinite(c) else p["entry"]) - p["entry"]) * p["shares"]
        if open_pos:
            invested_days += 1
        equity.append(mtm)
        peak = max(peak, mtm)
        max_dd = max(max_dd, (peak - mtm) / peak * 100)
    if trades_out is not None:
        trades_out.extend(closed)
    return _result(mkt, name, start, end, capital, slip, closed, equity, max_dd, invested_days)


def _result(mkt, name, start, end, capital, slip, closed, equity, max_dd, invested_days):
    spy = capital * mkt.spy_C[end] / (mkt.spy_O[start] * (1 + slip))
    spy_curve = mkt.spy_C[start:end + 1]
    spy_dd = float(np.max(1 - spy_curve / np.maximum.accumulate(spy_curve)) * 100)
    n = len(closed)
    nets = np.array([c["net_pct"] for c in closed]) if closed else np.array([0.0])
    exc = np.array([c["excess_pct"] for c in closed]) if closed else np.array([0.0])
    t_stat = float(nets.mean() / (nets.std(ddof=1) / math.sqrt(n))) if n > 2 and nets.std() > 0 else 0.0
    excess_t = float(exc.mean() / (exc.std(ddof=1) / math.sqrt(n))) if n > 2 and exc.std() > 0 else 0.0
    final = equity[-1] if equity else capital
    years = (end - start + 1) / 252
    why = []
    if n < BAR["min_trades"]:
        why.append(f"only {n} trades (need {BAR['min_trades']})")
    if final <= spy:
        why.append("did not beat SPY")
    if max_dd >= BAR["max_drawdown_pct"]:
        why.append(f"drawdown {max_dd:.1f}% (limit {BAR['max_drawdown_pct']:.0f}%)")
    return Result(name, mkt.dates[start], mkt.dates[end], n, float((nets > 0).mean() * 100) if closed else 0.0,
                  float(nets.mean()) if closed else 0.0, t_stat, float(exc.mean()) if closed else 0.0, excess_t,
                  round(final, 2), round(spy, 2), round((final / spy - 1) * 100, 2), round(max_dd, 2),
                  round(spy_dd, 2), round(((final / capital) ** (1 / years) - 1) * 100, 2) if final > 0 else -100.0,
                  round(invested_days / max(1, end - start + 1) * 100, 1), not why, why)


def plan_luck_check(mkt, events, rules, start, end, plan_kw, seeds=20, capital=12000.0):
    """Random twins (same days, random liquid stocks) with the same kind of plan drawn on their own charts."""
    mine = simulate_plans(mkt, planned(mkt, events, **plan_kw), rules, start, end, capital).final_equity
    twins = [simulate_plans(mkt, planned(mkt, random_twin(mkt, events, k), **plan_kw), rules, start, end,
                            capital).final_equity for k in range(seeds)]
    return {"signal": mine, "twin_median": float(np.median(twins)),
            "beat_share": float(np.mean([mine > x for x in twins]))}
