"""VWAP + EMA9 intraday rule (from a reel, 2026-12-09): on 3-minute bars, VWAP sets the direction and EMA9
confirms momentum. Long when EMA9 is above VWAP and price confirms; short is the mirror. Always flat by the
close (day trades). Free study: no orders, no model calls.

Signals are read at a bar's close and filled at the NEXT bar's open, with slippage on both sides.

entry: 0 = "cross"    EMA9 crosses VWAP this bar and the close is beyond EMA9 (the confluence flip)
       1 = "pullback" EMA9 has been beyond VWAP for 3 bars, the bar tags EMA9 and closes back beyond
                      both EMA9 and VWAP (the "buy the pullback to the 9" version)
exit:  0 = "ema"      first close back through EMA9 (next open)
       1 = "vwap"     first close back through VWAP (next open)
       2 = "2R"       stop at the signal bar's low or VWAP (whichever is further), target 2x that risk,
                      checked inside each bar (stop first); anything open is sold at the close
"""
import numpy as np

try:
    from numba import njit
except ImportError:  # pragma: no cover - pure Python fallback (slow but correct)
    def njit(*a, **k):
        if a and callable(a[0]):
            return a[0]
        return lambda f: f

ENTRIES = ["cross", "pullback"]
EXITS = ["ema", "vwap", "2R"]


def indicators(day, o, h, l, c, v, span=9):
    """Session VWAP (resets each day, typical price) and EMA of closes (continuous across days, as charts do)."""
    tp = (h + l + c) / 3.0
    pv, vv = tp * v, v.astype(np.float64)
    vwap = np.empty_like(c)
    ema = np.empty_like(c)
    a = 2.0 / (span + 1)
    _ind(day, pv, vv, c, tp, a, vwap, ema)
    return vwap, ema


@njit(cache=True)
def _ind(day, pv, vv, c, tp, a, vwap, ema):
    cp = 0.0
    cv = 0.0
    for i in range(c.shape[0]):
        if i == 0 or day[i] != day[i - 1]:
            cp = 0.0
            cv = 0.0
        cp += pv[i]
        cv += vv[i]
        vwap[i] = cp / cv if cv > 0 else tp[i]
        ema[i] = c[i] if i == 0 else ema[i - 1] + a * (c[i] - ema[i - 1])


@njit(cache=True)
def run_rule(day, bar, last, o, h, l, c, ema, vwap, entry, exit_, shorts, skip, last_entry, max_day, slip, rnd):
    """One symbol's bars (oldest first). bar = index of the bar in its session (0 = 9:30), last = 1 on a
    session's final bar. entry 2 = random twin: enter where rnd[i] is +1/-1 (same exits, costs and limits).
    Returns trades as columns: entry index, exit index, direction (+1/-1), net return."""
    n = c.shape[0]
    ei = np.empty(n, np.int64)
    xi = np.empty(n, np.int64)
    dr = np.empty(n, np.int64)
    rt = np.empty(n, np.float64)
    k = 0
    pos = 0
    px = 0.0
    stop = 0.0
    tgt = 0.0
    at = 0
    pend = 0
    pstop = 0.0
    xnext = False
    today = 0
    for i in range(n):
        if i == 0 or day[i] != day[i - 1]:
            today = 0
            pend = 0
        if pos != 0 and xnext:
            rt[k] = pos * (o[i] - px) / px - 2 * slip
            ei[k] = at
            xi[k] = i
            dr[k] = pos
            k += 1
            pos = 0
            xnext = False
        if pend != 0:
            pos = pend
            px = o[i]
            at = i
            pend = 0
            today += 1
            risk = abs(px - pstop)
            if risk <= px * 0.001:
                risk = px * 0.001
            stop = px - pos * risk
            tgt = px + pos * 2 * risk
        if pos != 0:
            out = -1.0
            if exit_ == 2:
                if pos == 1:
                    if l[i] <= stop:
                        out = min(o[i], stop) if i != at else stop
                    elif h[i] >= tgt:
                        out = max(o[i], tgt) if i != at else tgt
                else:
                    if h[i] >= stop:
                        out = max(o[i], stop) if i != at else stop
                    elif l[i] <= tgt:
                        out = min(o[i], tgt) if i != at else tgt
            if out < 0 and last[i] == 1:
                out = c[i]
            if out > 0:
                rt[k] = pos * (out - px) / px - 2 * slip
                ei[k] = at
                xi[k] = i
                dr[k] = pos
                k += 1
                pos = 0
            elif exit_ == 0 and pos * (c[i] - ema[i]) < 0:
                xnext = True
            elif exit_ == 1 and pos * (c[i] - vwap[i]) < 0:
                xnext = True
        if pos == 0 and last[i] == 0 and bar[i] >= max(skip, 3) and bar[i] <= last_entry and today < max_day:
            sig = 0
            if entry == 2:
                sig = rnd[i] if (shorts or rnd[i] > 0) else 0
            for d in (1, -1):
                if entry == 2:
                    break
                if d == -1 and not shorts:
                    continue
                if entry == 0:
                    if d * (ema[i] - vwap[i]) > 0 and d * (ema[i - 1] - vwap[i - 1]) <= 0 and d * (c[i] - ema[i]) > 0:
                        sig = d
                else:
                    if (d * (ema[i] - vwap[i]) > 0 and d * (ema[i - 1] - vwap[i - 1]) > 0
                            and d * (ema[i - 2] - vwap[i - 2]) > 0 and d * (ema[i - 3] - vwap[i - 3]) > 0
                            and d * (c[i] - ema[i]) > 0 and d * (c[i] - vwap[i]) > 0
                            and ((d == 1 and l[i] <= ema[i]) or (d == -1 and h[i] >= ema[i]))):
                        sig = d
                if sig != 0:
                    break
            if sig != 0:
                pend = sig
                if exit_ == 2:
                    pstop = min(l[i], vwap[i]) if sig == 1 else max(h[i], vwap[i])
    return ei[:k], xi[:k], dr[:k], rt[:k]


def portfolio(trades, days, start_day, end_day, slots, start=10_000.0, pdt=False):
    """trades: list of (day, entry_key, exit_key, net_return), keys = day*1000 + bar. Each trade takes one of
    `slots` equal slices of the day's opening equity; a slot frees when its trade exits. pdt=True allows at
    most 3 day trades in any 5 sessions (US pattern-day-trader rule for margin accounts under $25k).
    Returns (final equity, max drawdown, trades taken, list of taken returns, daily equity)."""
    sel = [t for t in trades if start_day <= t[0] <= end_day]
    sel.sort(key=lambda t: (t[1], t[2]))
    eq = start
    peak, dd = start, 0.0
    taken, rets, curve = 0, [], []
    sess = [d for d in days if start_day <= d <= end_day]
    by_day = {}
    for t in sel:
        by_day.setdefault(t[0], []).append(t)
    recent = []  # session numbers of recent day trades (for PDT)
    for si, d in enumerate(sess):
        free_at = [0] * slots
        pnl = 0.0
        size = eq / slots
        for t in by_day.get(d, ()):
            if pdt:
                recent = [x for x in recent if x > si - 5]
                if len(recent) >= 3:
                    continue
            j = next((j for j in range(slots) if free_at[j] <= t[1]), -1)
            if j < 0:
                continue
            free_at[j] = t[2]
            pnl += size * t[3]
            taken += 1
            rets.append(t[3])
            if pdt:
                recent.append(si)
        eq += pnl
        peak = max(peak, eq)
        dd = max(dd, 1 - eq / peak)
        curve.append((d, eq))
    return eq, dd, taken, rets, curve
