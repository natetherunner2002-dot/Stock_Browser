"""Signal lab: test trading signals on years of real daily bars, leak-free, after costs, against SPY.

Every candidate signal the agents vote on has to pass here before it can go live. No network, no model calls.

How a signal is tested
    decide   at day t's close, using only bars up to and including t (and events published before then)
    enter    at day t+1's open, plus slippage (5 basis points a side by default), as a long or a short
    exit     at the close of the hold-th session (the entry day counts as 1), or earlier at the stop
    size     the account is split into `slots` equal positions; a signal is skipped when every slot is
             full or the stock is already held; when more signals come in than slots, the strongest win
    costs    slippage on both fills, SEC/FINRA fees on sales, and an optional AI bill per trading day
    compare  the same dollars in SPY, bought at the first open and held

The bar (the real-money bar Nate agreed on 2026-12-07)
    beats SPY after all costs, over 50 or more trades, with a maximum drawdown under 10%.
    It must hold on the DEV years (where signals are chosen and tuned) AND on the HOLDOUT, the newest
    part, which is scored once per signal so tuning cannot leak into it.

Known caveats, written into every report
    survivorship: the stock list is today's S&P 500 + Nasdaq-100, so stocks that dropped out are missing
    (this flatters buying); shorts assume shares can always be borrowed at no cost.
"""
from __future__ import annotations

import gzip
import json
import math
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta

import numpy as np

BENCHMARK = "SPY"
BAR = {"min_trades": 50, "max_drawdown_pct": 10.0}


# ---------------------------------------------------------------------------------------------- market data
class Market:
    """Bars on one shared calendar (SPY's trading days). Arrays are (stocks, days); missing days are NaN."""

    def __init__(self, bars: dict, earnings: dict | None = None):
        if BENCHMARK not in bars:
            raise ValueError("bars need SPY for the calendar and the benchmark")
        from .bar_fixes import clean_bars
        bars, self.fixes = clean_bars(bars)
        self.dates = [b[0] for b in bars[BENCHMARK]]
        self.ix = {d: i for i, d in enumerate(self.dates)}
        self.syms = sorted(s for s in bars if s != BENCHMARK)
        self.si = {s: i for i, s in enumerate(self.syms)}
        S, T = len(self.syms), len(self.dates)
        self.O, self.H, self.L, self.C, self.V = (np.full((S, T), np.nan) for _ in range(5))
        for s in self.syms:
            i = self.si[s]
            for d, o, h, l, c, v in bars[s]:
                t = self.ix.get(d)
                if t is not None:
                    self.O[i, t], self.H[i, t], self.L[i, t], self.C[i, t], self.V[i, t] = o, h, l, c, v
        spy = np.array([b[1:6] for b in bars[BENCHMARK]], dtype=float)
        self.spy_O, self.spy_H, self.spy_L, self.spy_C, self.spy_V = spy.T
        self.earnings = {}  # {sym: sorted list of reaction-day indexes}
        if earnings:
            self.set_earnings(earnings)

    @classmethod
    def load(cls, bars_path, earnings_path=None):
        with gzip.open(bars_path, "rt") as f:
            bars = json.load(f)["bars"]
        earn = None
        if earnings_path:
            with gzip.open(earnings_path, "rt") as f:
                earn = json.load(f)["earnings"]
        return cls(bars, earn)

    def truncated(self, t_end):
        """A copy that only knows days 0..t_end (used by the no-lookahead tests)."""
        m = object.__new__(Market)
        m.dates, m.syms, m.si = self.dates[:t_end + 1], self.syms, self.si
        m.ix = {d: i for i, d in enumerate(m.dates)}
        for k in ("O", "H", "L", "C", "V"):
            setattr(m, k, getattr(self, k)[:, :t_end + 1].copy())
            setattr(m, "spy_" + k, getattr(self, "spy_" + k)[:t_end + 1].copy())
        m.earnings = {s: [t for t in ts if t <= t_end] for s, ts in self.earnings.items()}
        return m

    def set_earnings(self, earnings):
        """SEC acceptance times (US Eastern wall time) -> the first session whose close comes after the
        release: before 16:00 ET that day's session (if it trades), otherwise the next session."""
        self.earnings = {}
        for sym, stamps in earnings.items():
            if sym not in self.si:
                continue
            days = set()
            for st in stamps:
                d, hm = st[:10], st[11:16]
                t = reaction_index(self.dates, d, after_close=hm >= "16:00")
                if t is not None:
                    days.add(t)
            self.earnings[sym] = sorted(days)


def reaction_index(dates, day, after_close):
    """Index of the first trading day >= day (> day when the news came after the close)."""
    lo, hi = 0, len(dates)
    while lo < hi:
        mid = (lo + hi) // 2
        if dates[mid] < day or (after_close and dates[mid] == day):
            lo = mid + 1
        else:
            hi = mid
    return lo if lo < len(dates) else None


# ----------------------------------------------------------------------------------------- feature helpers
def lag(a, k=1):
    out = np.full_like(a, np.nan)
    if a.ndim == 1:
        out[k:] = a[:-k]
    else:
        out[:, k:] = a[:, :-k]
    return out


def ret(a, k=1):
    """k-day return ending at t (uses t and t-k only)."""
    return a / lag(a, k) - 1


def rolling_mean(a, n):
    """Mean of the last n values ending at t (inclusive); NaN until n values exist."""
    x = np.where(np.isnan(a), 0.0, a)
    cnt = (~np.isnan(a)).astype(float)
    cs = np.cumsum(x, axis=-1)
    cc = np.cumsum(cnt, axis=-1)
    s = cs.copy()
    c = cc.copy()
    s[..., n:] = cs[..., n:] - cs[..., :-n]
    c[..., n:] = cc[..., n:] - cc[..., :-n]
    out = s / np.where(c > 0, c, np.nan)
    out[..., :n - 1] = np.nan
    out[c < n * 0.8] = np.nan
    return out


def rolling_std(a, n):
    m = rolling_mean(a, n)
    m2 = rolling_mean(a * a, n)
    return np.sqrt(np.maximum(m2 - m * m, 0))


def rolling_max(a, n):
    out = np.full_like(a, np.nan)
    T = a.shape[-1]
    for t in range(n - 1, T):
        w = a[..., t - n + 1:t + 1]
        with np.errstate(all="ignore"):
            out[..., t] = np.nanmax(w, axis=-1) if np.any(~np.isnan(w)) else np.nan
    return out


# --------------------------------------------------------------------------------------------- signals
@dataclass
class Event:
    t: int          # decision day (signal known at this day's close)
    sym: int        # stock index
    side: int       # +1 buy, -1 short
    score: float    # higher wins when there are more signals than slots
    info: dict = field(default_factory=dict)


@dataclass
class Rules:
    slots: int = 10                 # equal positions the account is split into
    hold: int = 5                   # sessions held, entry day counts as 1
    stop_pct: float | None = None   # stop loss from entry (None: no stop)
    slippage_bp: float = 5.0
    sell_fee_pct: float = 0.003
    ai_cost_per_day: float = 0.0    # dollars a trading day (signals here are free; set for paid confirmation)
    max_new_per_day: int | None = None
    spy_hedge: bool = False         # short the same dollars of SPY against every long (and the reverse)
    exit_on_turn: bool = False      # get out at the close of the first day that moves against the trade
                                    # (for a short: the first up day; for a long: the first down day)
    trail_pct: float | None = None  # trailing stop: exit once price comes back this % from its best close
    borrow_pct_year: float = 1.0    # cost of borrowing shares to short, % a year (large caps are usually 0.25-0.5%)
    park: str | None = None         # idle cash: None stays cash; "spy" holds SPY; "spy_trend" holds SPY only
                                    # while SPY closed above its 200-day average the day before


def events_from_mask(mask, score, side):
    S, T = mask.shape
    out = []
    ss, tt = np.nonzero(mask)
    for s, t in zip(ss, tt):
        out.append(Event(int(t), int(s), side, float(score[s, t])))
    return out


# ------------------------------------------------------------------------------------------- simulation
@dataclass
class Result:
    name: str
    start: str
    end: str
    trades: int
    win_rate: float
    avg_net_pct: float
    t_stat: float
    excess_pct_avg: float   # average trade minus the average stock over the same days (survivorship-free-ish)
    excess_t: float
    final_equity: float
    spy_equity: float
    excess_pct: float
    max_dd_pct: float
    spy_max_dd_pct: float
    cagr_pct: float
    exposure_pct: float
    passed: bool
    why: list

    def line(self):
        flag = "PASS" if self.passed else "fail"
        return (f"{flag} {self.name:<34} {self.start}..{self.end} trades {self.trades:>4}  win {self.win_rate:5.1f}%  "
                f"avg {self.avg_net_pct:+.2f}% (t {self.t_stat:+.1f}) vs avg stock {self.excess_pct_avg:+.2f}% (t {self.excess_t:+.1f})  ${self.final_equity:,.0f} vs SPY ${self.spy_equity:,.0f}  "
                f"DD {self.max_dd_pct:.1f}% (SPY {self.spy_max_dd_pct:.1f}%)")


def simulate(mkt: Market, events, rules: Rules, start: int, end: int, capital=12000.0, name="signal",
             trades_out=None):
    """Day-by-day portfolio replay between day indexes start..end (inclusive). Events decided on day t enter
    at t+1's open, so an event on `end` is never traded and an event before `start - 1` is ignored."""
    slip = rules.slippage_bp / 1e4
    by_day = {}
    for e in events:
        if start - 1 <= e.t < end:
            by_day.setdefault(e.t, []).append(e)
    realized, open_pos, closed = capital, [], []
    equity, invested_days = [], 0
    peak, max_dd = capital, 0.0
    spy_sma = None
    if rules.park:
        c = mkt.spy_C
        spy_sma = np.array([c[max(0, i - 199):i + 1].mean() if i >= 199 else np.nan for i in range(len(c))])
    parked_prev = False
    for t in range(start, end + 1):
        # 1) enter yesterday's signals at today's open
        todays = sorted(by_day.get(t - 1, []), key=lambda e: -e.score)
        held = {p["sym"] for p in open_pos}
        eq_prev = equity[-1] if equity else capital
        new = 0
        for e in todays:
            if len(open_pos) >= rules.slots or (rules.max_new_per_day and new >= rules.max_new_per_day):
                break
            o = mkt.O[e.sym, t]
            if e.sym in held or not np.isfinite(o) or o <= 0:
                continue
            in_use = sum(q["alloc"] for q in open_pos)
            alloc = min(eq_prev / rules.slots, eq_prev - in_use)  # never more than the account (no leverage)
            if alloc < 1:
                continue
            px = o * (1 + slip * e.side)
            sh = alloc / px
            pos = {"sym": e.sym, "side": e.side, "entry": px, "shares": sh, "t0": t, "alloc": alloc, "info": e.info}
            if rules.spy_hedge and np.isfinite(mkt.spy_O[t]):
                pos["hedge_entry"] = mkt.spy_O[t] * (1 - slip * e.side)
            open_pos.append(pos)
            held.add(e.sym)
            new += 1
        # 2) stops and planned exits
        still = []
        for p in open_pos:
            i, side = p["sym"], p["side"]
            lo, hi, c = mkt.L[i, t], mkt.H[i, t], mkt.C[i, t]
            exit_px, kind = None, None
            if rules.stop_pct is not None and np.isfinite(lo):
                stop = p["entry"] * (1 - side * rules.stop_pct / 100)
                o = mkt.O[i, t]
                if side > 0 and lo <= stop:
                    exit_px, kind = (min(o, stop) if t > p["t0"] else stop), "stop"
                elif side < 0 and hi >= stop:
                    exit_px, kind = (max(o, stop) if t > p["t0"] else stop), "stop"
            if exit_px is None and np.isfinite(c):
                best = p.get("best", p["entry"])
                if rules.trail_pct is not None and t > p["t0"] and side * (best - c) / best * 100 >= rules.trail_pct:
                    exit_px, kind = c, "trail"
                elif rules.exit_on_turn and t > p["t0"] and np.isfinite(mkt.C[i, t - 1]) \
                        and side * (c - mkt.C[i, t - 1]) < 0:
                    exit_px, kind = c, "turn"
                p["best"] = max(best, c) if side > 0 else min(best, c)
            if exit_px is None and (t - p["t0"] + 1 >= rules.hold or t == end) and np.isfinite(c):
                exit_px, kind = c, "time"
            if exit_px is None:
                still.append(p)
                continue
            px = exit_px * (1 - slip * side)
            gross = side * (px - p["entry"]) * p["shares"]
            fee = (px if side > 0 else p["entry"]) * p["shares"] * rules.sell_fee_pct / 100
            pnl = gross - fee
            if side < 0:
                pnl -= p["alloc"] * rules.borrow_pct_year / 100 * (t - p["t0"] + 1) / 252
            if "hedge_entry" in p and np.isfinite(mkt.spy_C[t]):
                h_exit = mkt.spy_C[t] * (1 + slip * side)
                pnl += -side * (h_exit / p["hedge_entry"] - 1) * p["alloc"]
            realized += pnl
            with np.errstate(all="ignore"):
                univ = float(np.nanmean(mkt.C[:, t] / mkt.O[:, p["t0"]] - 1)) * 100  # the average stock, same days
            net = pnl / p["alloc"] * 100
            rec = {"sym": mkt.syms[i], "side": side, "entry_day": mkt.dates[p["t0"]], "exit_day": mkt.dates[t],
                   "net_pct": net, "excess_pct": net - side * univ, "exit": kind, **p["info"]}
            closed.append(rec)
        open_pos = still
        # 3) mark to market at the close
        realized -= rules.ai_cost_per_day
        if rules.park and t > start:
            # idle money (decided at yesterday's close) earns SPY's move from yesterday's close to today's
            on = rules.park == "spy" or (np.isfinite(spy_sma[t - 1]) and mkt.spy_C[t - 1] > spy_sma[t - 1])
            idle = max(0.0, (equity[-1] if equity else capital) - sum(q["alloc"] for q in open_pos))
            if on:
                realized += idle * (mkt.spy_C[t] / mkt.spy_C[t - 1] - 1)
            if on != parked_prev:
                realized -= idle * slip  # buying or selling the parked SPY
            parked_prev = on
        mtm = realized
        for p in open_pos:
            c = mkt.C[p["sym"], t]
            c = c if np.isfinite(c) else p["entry"]
            val = p["side"] * (c - p["entry"]) * p["shares"]
            if "hedge_entry" in p and np.isfinite(mkt.spy_C[t]):
                val += -p["side"] * (mkt.spy_C[t] / p["hedge_entry"] - 1) * p["alloc"]
            mtm += val
        if open_pos:
            invested_days += 1
        equity.append(mtm)
        peak = max(peak, mtm)
        max_dd = max(max_dd, (peak - mtm) / peak * 100)
    if trades_out is not None:
        trades_out.extend(closed)
    spy = capital * mkt.spy_C[end] / (mkt.spy_O[start] * (1 + slip))
    spy_curve = mkt.spy_C[start:end + 1]
    spy_dd = float(np.max(1 - spy_curve / np.maximum.accumulate(spy_curve)) * 100)
    nets = np.array([c["net_pct"] for c in closed]) if closed else np.array([0.0])
    n = len(closed)
    t_stat = float(nets.mean() / (nets.std(ddof=1) / math.sqrt(n))) if n > 2 and nets.std() > 0 else 0.0
    exc = np.array([c["excess_pct"] for c in closed]) if closed else np.array([0.0])
    excess_t = float(exc.mean() / (exc.std(ddof=1) / math.sqrt(n))) if n > 2 and exc.std() > 0 else 0.0
    years = (end - start + 1) / 252
    final = equity[-1] if equity else capital
    why = []
    if n < BAR["min_trades"]:
        why.append(f"only {n} trades (need {BAR['min_trades']})")
    if final <= spy:
        why.append("did not beat SPY")
    if max_dd >= BAR["max_drawdown_pct"]:
        why.append(f"drawdown {max_dd:.1f}% (limit {BAR['max_drawdown_pct']:.0f}%)")
    return Result(name, mkt.dates[start], mkt.dates[end], n, float((nets > 0).mean() * 100) if closed else 0.0,
                  float(nets.mean()) if closed else 0.0, t_stat, float(exc.mean()) if closed else 0.0, excess_t,
                  round(final, 2), round(spy, 2),
                  round((final / spy - 1) * 100, 2), round(max_dd, 2), round(spy_dd, 2),
                  round(((final / capital) ** (1 / years) - 1) * 100, 2) if final > 0 else -100.0,
                  round(invested_days / max(1, end - start + 1) * 100, 1), not why, why)


# ------------------------------------------------------------------------------------------- the split
def periods(mkt: Market, warmup=260, holdout_frac=0.4, first_day=None):
    """(dev_start, dev_end, hold_start, hold_end) day indexes. The first `warmup` days only feed features;
    first_day (YYYY-MM-DD) starts later, e.g. where the headlines begin."""
    T = len(mkt.dates)
    start = warmup
    if first_day:
        start = max(start, next((i for i, d in enumerate(mkt.dates) if d >= first_day), T - 1))
    cut = start + int((T - 1 - start) * (1 - holdout_frac))
    return start, cut, cut + 1, T - 1


def evaluate(mkt, name, events, rules, capital=12000.0, holdout=True, first_day=None):
    """Dev result, and the holdout result when asked. Both must pass for a signal to go live."""
    ds, de, hs, he = periods(mkt, first_day=first_day)
    dev = simulate(mkt, events, rules, ds, de, capital, name)
    hold = simulate(mkt, events, rules, hs, he, capital, name) if holdout else None
    return dev, hold


def to_json(res):
    return asdict(res) if res else None


# ------------------------------------------------------------------------------------ the luck baseline
def random_twin(mkt: Market, events, seed=0, min_dollars=20e6):
    """Same days, same sides, same number of trades, but random liquid stocks. Today's index list makes
    almost any buying look good (survivorship), so a signal only counts if it beats its random twin."""
    rng = np.random.default_rng(seed)
    dv = np.where(np.isfinite(mkt.C * mkt.V), mkt.C * mkt.V, 0)
    out = []
    by_t = {}
    for e in events:
        by_t.setdefault(e.t, []).append(e)
    for t, evs in by_t.items():
        ok = np.nonzero((dv[:, t] >= min_dollars) & np.isfinite(mkt.C[:, t]))[0]
        if len(ok) == 0:
            continue
        pick = rng.choice(ok, size=min(len(evs), len(ok)), replace=False)
        for e, s in zip(evs, pick):
            out.append(Event(t, int(s), e.side, e.score, {"setup": "random"}))
    return out


def luck_check(mkt, events, rules, start, end, seeds=20, capital=12000.0):
    """Final equity of the signal and of `seeds` random twins over the same window: the share of twins
    the signal beat (needs 90%+ to count as skill rather than luck or survivorship)."""
    mine = simulate(mkt, events, rules, start, end, capital).final_equity
    twins = [simulate(mkt, random_twin(mkt, events, k), rules, start, end, capital).final_equity for k in range(seeds)]
    return {"signal": mine, "twin_median": float(np.median(twins)),
            "beat_share": float(np.mean([mine > x for x in twins]))}
