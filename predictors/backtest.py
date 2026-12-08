"""Backtest: replay the agents' free decision rules over years of real daily bars. No network, no model calls.

What is replayed, day by day (decision at day D's close, trade on the next session N):

    Clayton  his v2 statistics model, but RE-FITTED WALK-FORWARD: at the start of every quarter the model
             is fitted again on data that ended before that quarter, then frozen for the quarter. The live
             model file was fitted on 2023-2025, so using it on those years would let it peek at the answers.
    scan     every stock in the S&P 500 + Nasdaq-100 with a year of history; Clayton's buy/sell calls
             (|expected move| >= z_call volatilities) ranked by the live scan score, top TOP_N a day.
    Taylor   side = Clayton's direction (the live rule when research is neutral); fixed risk rules: buy at N's
             open, 5% stop checked against N's low (high for a short), otherwise sold at N's close.
    costs    slippage on every fill (default 5 basis points a side), SEC/FINRA sell fees, and the agents'
             AI bill per trading day (default $0.50, what the daily round costs now).
    lessons  optional walk-forward learning loop: at every quarter, the losing patterns in the backtest's
             OWN earlier trades become "avoid" rules for the next quarter only (see learn_lessons).

Patrick, Matthew and Cameron are paid language models, so they are not replayed here (thousands of calls),
and a model whose training ended after a test day already knows what happened next. A small paid
sample on days after the model's training cutoff is a separate step.

No lookahead: a decision on day D only reads bars dated D or earlier; the next session's open, low/high
and close are read only to execute the trade, after the decision is fixed. Tests check this.
Known bias: the stock list is today's index members (companies that later dropped out are missing),
which flatters long trades. Stated in the report.
"""
import gzip
import json
import math
import os
import zlib
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field

from . import clayton_stats as cs
from . import clayton_tuning as ct

BENCH = "SPY"
WARMUP = 260            # closes needed before the first decision (Clayton's 250-day features + live window)
SPY_DAYS = 6            # SPY closes Clayton sees live (market_data.BENCH_DAYS)
MIN_TRAIN_DAYS = 250    # trading days of samples before the first fit
TRAIN_STRIDE = 3        # every 3rd decision day per stock goes into the training set


@dataclass
class Settings:
    start_usd: float = 12000.0
    top_n: int = 3                 # trades a day at most (the daily round runs full rounds on the top 3)
    sides: str = "both"            # both | long
    slippage_bps: float = 5.0      # per fill, against us
    sell_fee_pct: float = 0.003    # SEC fee + FINRA TAF on sale value, about 0.003%
    stop_loss_pct: float = 5.0     # Taylor's stop
    min_price_usd: float = 1.0     # Taylor's penny-stock rule
    min_dollar_volume: float = 20e6  # skip stocks trading under $20M a day (20-day average), fills get worse
    ai_cost_per_day_usd: float = 0.50
    z_call: float | None = None    # None: chosen walk-forward on each training window, as the tuning test does
    learn: bool = False            # apply walk-forward lessons ("avoid" rules from earlier losing trades)
    refit: str = "quarter"         # quarter | once (fit once before the test window, then freeze)
    label: str = ""


# ------------------------------------------------------------------ data

def load_bars(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as f:
        d = json.load(f)
    if "bars" in d:
        return d["bars"], d.get("feed"), d.get("fetched_utc")
    # closes-only history (clayton-data branch): open = high = low = close, for development only
    return ({s: [[x, c, c, c, c, 0] for x, c in b] for s, b in d["closes"].items()},
            d.get("feed"), d.get("fetched_utc"))


def _symbol_rows(args):
    """Every possible decision day for one stock: Clayton's features from bars up to D only, plus the next
    session's prices kept apart under 'next' (read only after the decision)."""
    sym, bars, spy_dates, spy_closes = args
    spy_pos = {d: i for i, d in enumerate(spy_dates)}
    closes = [b[4] for b in bars]
    out = []
    for i in range(WARMUP - 1, len(bars)):
        d = bars[i][0]
        j = spy_pos.get(d)
        if j is None or closes[i] <= 0 or min(closes[i - WARMUP + 1:i + 1]) <= 0:
            continue
        f = cs.model_features(closes[i - WARMUP + 1:i + 1], spy_closes[max(0, j - SPY_DAYS + 1):j + 1])
        dv = sum(b[4] * b[5] for b in bars[max(0, i - 19):i + 1]) / min(20, i + 1)
        row = {"sym": sym, "date": d, "close": closes[i], "dollar_volume": dv,
               **{k: f[k] for k in ("r1", "m5", "m20", "m60", "m250", "trend", "spy_r1", "spy_m5",
                                    "sd20", "sd60", "sd250", "ewma")}}
        nxt = spy_dates[j + 1] if j + 1 < len(spy_dates) else None
        if nxt and i + 1 < len(bars) and bars[i + 1][0] == nxt and bars[i + 1][1] > 0:
            _, o, h, lo, c, _v = bars[i + 1]
            row["next"] = {"date": nxt, "open": o, "high": h, "low": lo, "close": c}
            row["actual"] = (c / closes[i] - 1) * 100       # close-to-close, what Clayton is fitted on
        out.append(row)
    return out


def build_rows(bars_by_sym, workers=None):
    spy = bars_by_sym[BENCH]
    spy_dates, spy_closes = [b[0] for b in spy], [b[4] for b in spy]
    jobs = [(s, b, spy_dates, spy_closes) for s, b in sorted(bars_by_sym.items())
            if s != BENCH and len(b) > WARMUP + 1]
    if workers == 1:
        return [r for j in jobs for r in _symbol_rows(j)]
    with ProcessPoolExecutor(max_workers=workers or os.cpu_count()) as ex:
        return [r for chunk in ex.map(_symbol_rows, jobs, chunksize=4) for r in chunk]


# ------------------------------------------------------------------ Clayton, fitted walk-forward

def _fit(samples):
    """Same pooled LAD fit, shrink factor and call threshold as the tuning test (clayton_tuning.run), on
    training samples only. numpy when available (same arithmetic, much faster)."""
    try:
        import numpy as np
    except ImportError:  # pragma: no cover
        np = None
    if np is None:
        beta = ct.fit_lad(samples)
    else:
        x = np.array([ct._x(s) for s in samples])
        y = np.clip(np.array([s["actual"] / max(s["sd60"], 0.05) for s in samples]), -6, 6)
        w = np.ones(len(y))
        k = x.shape[1]
        reg = np.eye(k) * 50.0
        reg[0, 0] = 0.0
        beta = np.zeros(k)
        for _ in range(25):
            xw = x * w[:, None]
            beta = np.linalg.solve(xw.T @ x + reg, xw.T @ y)
            w = 1.0 / np.maximum(np.abs(y - x @ beta), 0.05)
        beta = beta.tolist()
    k_lad = ct.best_k(samples, lambda s: ct.lad_mu(s, beta))
    mu_fn = lambda s: k_lad * ct.lad_mu(s, beta)  # noqa: E731
    table = ct.abstain_table(samples, mu_fn, "blend")
    ok = [r for r in table if r["share"] >= ct.MIN_CALL_SHARE and r["z"] > 0 and r["hit"] is not None]
    z_call = max(ok, key=lambda r: r["hit"])["z"] if ok else 0.1
    return {"beta": beta, "k": k_lad, "z_call": z_call, "n": len(samples),
            "from": min(s["date"] for s in samples), "to": max(s["date"] for s in samples)}


def clayton_view(row, model, z_call):
    """Clayton's expected move, volatility, z and call for one row (same formulas as clayton_stats.analyze)."""
    mu = model["k"] * ct.lad_mu(row, model["beta"])
    vol = max(cs.model_volatility(row), 0.05)
    z = mu / vol
    return mu, vol, z, abs(z) >= z_call and mu != 0


def quarter_starts(dates):
    out, seen = [], set()
    for d in dates:
        q = (d[:4], (int(d[5:7]) - 1) // 3)
        if q not in seen:
            seen.add(q)
            out.append(d)
    return out


# ------------------------------------------------------------------ trading

def scan_score(z):
    """The live scan score with no research: a call counts most, then min(|z|, 0.2) (market_data.scan_score);
    ties broken by |z| so the replay is deterministic."""
    return (2.0 + min(abs(z), 0.2) * 2.5, abs(z))


def execute(side, nxt, s: Settings):
    """Fill at the next open, stop at -stop_loss_pct from the fill (checked against the day's low/high),
    otherwise sell at the close. Returns (net return %, exit kind). Slippage on both fills, fees on the sale."""
    slip = s.slippage_bps / 1e4
    if side == "BUY":
        entry = nxt["open"] * (1 + slip)
        stop = entry * (1 - s.stop_loss_pct / 100)
        if nxt["low"] <= stop:
            exit_px, kind = min(stop, nxt["open"]) * (1 - slip), "stop"
        else:
            exit_px, kind = nxt["close"] * (1 - slip), "close"
        gross = exit_px / entry - 1
        fee = exit_px / entry * s.sell_fee_pct / 100
    else:
        entry = nxt["open"] * (1 - slip)          # the short sale
        stop = entry * (1 + s.stop_loss_pct / 100)
        if nxt["high"] >= stop:
            exit_px, kind = max(stop, nxt["open"]) * (1 + slip), "stop"
        else:
            exit_px, kind = nxt["close"] * (1 + slip), "close"
        gross = 1 - exit_px / entry
        fee = s.sell_fee_pct / 100                # fee on the opening sale
    return (gross - fee) * 100, kind


def trade_context(row, side, nxt, z, vol):
    """What a lesson may look at: known at the decision close, or at the open just before the fill."""
    sign = 1 if side == "BUY" else -1
    gap = (nxt["open"] / row["close"] - 1) * 100
    return {
        "side": side,
        "gap_with_pct": round(gap * sign, 3),                 # open moved in the trade's favour already
        "vol_pct": round(vol, 3),
        "move5_with_pct": round(row["m5"] * 5 * sign, 3),     # last 5 days' move in the trade's direction
        "spy_r1_pct": round(row["spy_r1"], 3),
        "z": round(z, 3),
    }


# Conditions a lesson can name. Each is knowable before the fill (gap: at the open, checked by Taylor's code).
CONDITIONS = {
    "short": ("short sales", lambda c: c["side"] == "SELL"),
    "long": ("buys", lambda c: c["side"] == "BUY"),
    "gap_with_big": ("trades where the stock had already opened 1%+ in our direction", lambda c: c["gap_with_pct"] >= 1.0),
    "gap_against_big": ("trades where the stock opened 1%+ against us", lambda c: c["gap_with_pct"] <= -1.0),
    "high_vol": ("very volatile stocks (daily volatility over 3%)", lambda c: c["vol_pct"] > 3.0),
    "chase": ("chasing a stock that already moved 8%+ our way in 5 days", lambda c: c["move5_with_pct"] >= 8.0),
    "knife": ("going against a stock that moved 8%+ the other way in 5 days", lambda c: c["move5_with_pct"] <= -8.0),
    "spy_drop": ("days after the S&P 500 fell 1%+", lambda c: c["spy_r1_pct"] <= -1.0),
    "spy_pop": ("days after the S&P 500 rose 1%+", lambda c: c["spy_r1_pct"] >= 1.0),
}
LESSON_MIN_TRADES = 30      # trades behind a lesson
LESSON_T = -1.5             # the pattern's average net return must be this many standard errors below zero


def learn_lessons(trades):
    """From earlier trades only: patterns whose trades lost money on average, clearly (t <= LESSON_T), in
    both the older and newer half of those trades. Returns {key: evidence}."""
    out = {}
    for key, (text, cond) in CONDITIONS.items():
        sel = [t for t in trades if cond(t["context"])]
        if len(sel) < LESSON_MIN_TRADES:
            continue
        rs = [t["net_pct"] for t in sel]
        m, sd = _mean(rs), _sd(rs)
        tstat = m / (sd / math.sqrt(len(rs))) if sd > 0 else 0.0
        half = len(sel) // 2
        older, newer = _mean(rs[:half]), _mean(rs[half:])
        if tstat <= LESSON_T and older < 0 and newer < 0:
            out[key] = {"text": f"Avoid {text}: {len(rs)} earlier trades averaged {m:+.2f}% after costs "
                                f"(older half {older:+.2f}%, newer half {newer:+.2f}%).",
                        "trades": len(rs), "avg_net_pct": round(m, 3), "t": round(tstat, 2)}
    return out


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def _sd(xs):
    return cs._sd(xs)


def run(rows, spy_bars, s: Settings, test_from=None, log=print, models=None):
    """The backtest. rows: build_rows output. Returns trades, the daily equity curve, the models and lessons."""
    by_date = {}
    for r in rows:
        by_date.setdefault(r["date"], []).append(r)
    dates = sorted(by_date)
    first_ok = dates[MIN_TRAIN_DAYS] if len(dates) > MIN_TRAIN_DAYS else dates[-1]
    test_from = max(test_from or first_ok, first_ok)
    test_dates = [d for d in dates if d >= test_from]
    refits = quarter_starts(test_dates) if s.refit == "quarter" else test_dates[:1]
    models = {} if models is None else models
    lessons_by_q, lessons, trades, model = {}, {}, [], None
    stride_rows = [r for r in rows if "actual" in r and zlib.crc32((r["sym"] + r["date"]).encode()) % TRAIN_STRIDE == 0]
    for d in test_dates:
        if d in refits:
            # train only on samples whose target day is before d (next date < d)
            if d not in models:
                train = [r for r in stride_rows if r["next"]["date"] < d]
                models[d] = _fit(train)
                log(f"  fit for {d}: {models[d]['n']} samples {models[d]['from']}..{models[d]['to']}, "
                    f"k={models[d]['k']:g}, z_call={models[d]['z_call']:g}")
            model = models[d]
            if s.learn:
                lessons = learn_lessons([t for t in trades if t["exit_date"] < d])
                lessons_by_q[d] = sorted(lessons)
        z_call = s.z_call if s.z_call is not None else model["z_call"]
        picks = []
        for r in by_date[d]:
            if "next" not in r or r["close"] < s.min_price_usd or r["dollar_volume"] < s.min_dollar_volume:
                continue
            mu, vol, z, call = clayton_view(r, model, z_call)
            if not call or (s.sides == "long" and mu < 0):
                continue
            picks.append((scan_score(z), r, mu, vol, z))
        picks.sort(key=lambda p: p[0], reverse=True)
        taken = 0
        for _, r, mu, vol, z in picks:
            if taken >= s.top_n:
                break
            side = "BUY" if mu > 0 else "SELL"
            nxt = r["next"]
            ctx = trade_context(r, side, nxt, z, vol)
            hit = [k for k in lessons if CONDITIONS[k][1](ctx)]
            net, kind = execute(side, nxt, s)
            t = {"decided": d, "exit_date": nxt["date"], "symbol": r["sym"], "side": side,
                 "expected_pct": round(mu, 3), "z": round(z, 3), "entry_open": nxt["open"], "close": nxt["close"],
                 "net_pct": round(net, 4), "exit": kind, "context": ctx}
            if hit:
                t["skipped_by_lessons"] = hit
                trades.append(t)    # kept for the record and later lessons, but not traded
                continue
            trades.append(t)
            taken += 1
    curve = equity_curve([t for t in trades if not t.get("skipped_by_lessons")], spy_bars, test_dates, s)
    return {"settings": asdict(s), "test_from": test_dates[0], "test_to": test_dates[-1], "trades": trades,
            "curve": curve, "models": {d: {k: v for k, v in m.items()} for d, m in models.items() if d in refits},
            "lessons_by_quarter": lessons_by_q, "lessons_now": learn_lessons(trades) if s.learn else {}}


def equity_curve(trades, spy_bars, test_dates, s: Settings):
    """Daily account value. Each trade gets 1/top_n of the account at that morning (no leverage); the AI
    bill is paid every trading day. SPY: buy and hold from the first decision close (dividends included)."""
    by_exit = {}
    for t in trades:
        by_exit.setdefault(t["exit_date"], []).append(t)
    spy = {b[0]: b[4] for b in spy_bars}
    days = [d for d in sorted(spy) if d > test_dates[0] and d <= max(spy)]
    eq, out = s.start_usd, []
    spy0 = spy[test_dates[0]]
    for d in days:
        day = by_exit.get(d, [])
        pnl = sum(eq / s.top_n * t["net_pct"] / 100 for t in day)
        eq = eq + pnl - s.ai_cost_per_day_usd
        out.append({"date": d, "equity": round(eq, 2), "spy": round(s.start_usd * spy[d] / spy0, 2), "trades": len(day)})
    return out


# ------------------------------------------------------------------ scoring

def drawdown(values):
    peak, worst = values[0] if values else 0, 0.0
    for v in values:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    return worst * 100


def summarize(res, s: Settings):
    traded = [t for t in res["trades"] if not t.get("skipped_by_lessons")]
    skipped = [t for t in res["trades"] if t.get("skipped_by_lessons")]
    curve = res["curve"]
    eq = [s.start_usd] + [c["equity"] for c in curve]
    spy = [s.start_usd] + [c["spy"] for c in curve]
    years = len(curve) / 252 if curve else 1
    daily = [b / a - 1 for a, b in zip(eq, eq[1:])]
    spy_daily = [b / a - 1 for a, b in zip(spy, spy[1:])]

    def sharpe(xs):
        sd = _sd(xs)
        return _mean(xs) / sd * math.sqrt(252) if sd > 0 else 0.0

    rs = [t["net_pct"] for t in traded]
    wins = [x for x in rs if x > 0]
    by_year = {}
    for t in traded:
        by_year.setdefault(t["exit_date"][:4], []).append(t["net_pct"])
    yearly_eq = {}
    for c in curve:
        yearly_eq.setdefault(c["date"][:4], []).append(c)
    prev_eq, prev_spy, years_out = s.start_usd, s.start_usd, {}
    for y, cs_ in sorted(yearly_eq.items()):
        years_out[y] = {"trades": len(by_year.get(y, [])), "avg_net_pct": round(_mean(by_year.get(y, [])), 3),
                        "agents_pct": round((cs_[-1]["equity"] / prev_eq - 1) * 100, 2),
                        "spy_pct": round((cs_[-1]["spy"] / prev_spy - 1) * 100, 2)}
        prev_eq, prev_spy = cs_[-1]["equity"], cs_[-1]["spy"]
    side = {}
    for t in traded:
        side.setdefault(t["side"], []).append(t["net_pct"])
    tstat = _mean(rs) / (_sd(rs) / math.sqrt(len(rs))) if len(rs) > 2 and _sd(rs) > 0 else 0.0
    out = {
        "label": s.label, "from": res["test_from"], "to": res["test_to"], "years": round(years, 2),
        "trades": len(traded), "skipped_by_lessons": len(skipped),
        "win_rate": round(len(wins) / len(rs), 3) if rs else None,
        "avg_net_pct": round(_mean(rs), 4), "t_stat": round(tstat, 2),
        "stops": sum(t["exit"] == "stop" for t in traded),
        "by_side": {k: {"trades": len(v), "avg_net_pct": round(_mean(v), 4),
                        "win_rate": round(sum(x > 0 for x in v) / len(v), 3)} for k, v in side.items()},
        "end_usd": round(eq[-1], 2), "spy_end_usd": round(spy[-1], 2),
        "return_pct": round((eq[-1] / s.start_usd - 1) * 100, 2),
        "spy_return_pct": round((spy[-1] / s.start_usd - 1) * 100, 2),
        "cagr_pct": round(((eq[-1] / s.start_usd) ** (1 / years) - 1) * 100, 2) if eq[-1] > 0 else -100.0,
        "spy_cagr_pct": round(((spy[-1] / s.start_usd) ** (1 / years) - 1) * 100, 2),
        "max_drawdown_pct": round(drawdown(eq), 2), "spy_max_drawdown_pct": round(drawdown(spy), 2),
        "sharpe": round(sharpe(daily), 2), "spy_sharpe": round(sharpe(spy_daily), 2),
        "ai_cost_usd": round(s.ai_cost_per_day_usd * len(curve), 2),
        "days_traded": sum(1 for c in curve if c["trades"]), "days": len(curve),
        "by_year": years_out,
    }
    out["bar"] = real_money_bar(out)
    return out


def real_money_bar(sm, min_trades=50, max_dd=10.0):
    checks = [
        (f"at least {min_trades} trades ({sm['trades']})", sm["trades"] >= min_trades),
        (f"beats SPY after all costs (${sm['end_usd']:,.0f} vs ${sm['spy_end_usd']:,.0f})", sm["end_usd"] > sm["spy_end_usd"]),
        (f"max drawdown under {max_dd:g}% ({sm['max_drawdown_pct']:.1f}%)", sm["max_drawdown_pct"] > -max_dd),
    ]
    return {"passed": all(ok for _, ok in checks), "checks": checks}


def mistakes(trades, n=15):
    """The worst trades and what they had in common: the raw material for lessons."""
    traded = [t for t in trades if not t.get("skipped_by_lessons")]
    worst = sorted(traded, key=lambda t: t["net_pct"])[:n]
    patterns = []
    base = _mean([t["net_pct"] for t in traded])
    for key, (text, cond) in CONDITIONS.items():
        sel = [t["net_pct"] for t in traded if cond(t["context"])]
        if len(sel) >= 20:
            sd = _sd(sel)
            patterns.append({"key": key, "pattern": text, "trades": len(sel), "avg_net_pct": round(_mean(sel), 3),
                             "win_rate": round(sum(x > 0 for x in sel) / len(sel), 3),
                             "t": round(_mean(sel) / (sd / math.sqrt(len(sel))), 2) if sd > 0 else 0.0,
                             "vs_all_pct": round(_mean(sel) - base, 3)})
    patterns.sort(key=lambda p: p["avg_net_pct"])
    return {"worst": worst, "patterns": patterns}
