"""Crowded-trade signals: the stock-market version of "fade the crowd once its momentum weakens".

The idea came from a crypto-perps pitch (fade coins where funding rates and open interest show a crowded side,
but only after momentum turns). Stocks have no funding rate; the closest free crowding gauges are
    crowded shorts  FINRA short interest (twice a month), as days-to-cover = short shares / average daily volume
    crowded longs   an extreme run-up (top few % of 21-day returns), optionally with little short interest
Momentum weakening is a price trigger at the day's close (crossing the 20-day average, a 10-day high/low, ...).

Leak rules: a short interest file counts only from 10 trading days after its settlement date (FINRA publishes
about 7-8 business days after), and is dropped once it is more than 30 trading days old.
"""
from __future__ import annotations

import gzip
import json

import numpy as np

from .signal_lab import Event, lag, ret, rolling_mean
from .signals import _features, bear_ok

PUBLISH_LAG = 10   # trading days from settlement to "known"
STALE = 30         # trading days a file stays usable


def load_short_interest(m, path):
    """Arrays (stocks, days): short shares, days-to-cover (FINRA's), change vs the previous file, all as of
    what was public at each day's close."""
    with gzip.open(path, "rt") as f:
        rows = json.load(f)["rows"]
    S, T = len(m.syms), len(m.dates)
    si, dtc, chg, age = (np.full((S, T), np.nan) for _ in range(4))
    for sym, recs in rows.items():
        i = m.si.get(sym)
        if i is None:
            continue
        for settle, cur, prev, adv, d in recs:
            t0 = _first_ge(m.dates, settle)
            if t0 is None or cur is None:
                continue
            ta = t0 + PUBLISH_LAG
            if ta >= T:
                continue
            te = min(T, ta + STALE)
            si[i, ta:te] = cur
            dtc[i, ta:te] = d if d is not None else (cur / adv if adv else np.nan)
            chg[i, ta:te] = (cur / prev - 1) if prev else np.nan
    m.short = {"si": si, "dtc": dtc, "chg": chg,
               # short shares vs the stock's own recent volume (our bars), a second days-to-cover
               "si_vol": si / np.where(rolling_mean(m.V, 20) > 0, rolling_mean(m.V, 20), np.nan)}
    return m.short


def _first_ge(dates, day):
    lo, hi = 0, len(dates)
    while lo < hi:
        mid = (lo + hi) // 2
        if dates[mid] < day:
            lo = mid + 1
        else:
            hi = mid
    return lo if lo < len(dates) else None


def _xs_rank(a, ok):
    """Cross-sectional percentile (0..1) of each column among `ok` stocks."""
    out = np.full_like(a, np.nan)
    for t in range(a.shape[1]):
        k = ok[:, t] & np.isfinite(a[:, t])
        if k.sum() >= 50:
            v = a[k, t]
            out[k, t] = (np.argsort(np.argsort(v)) + 0.5) / len(v)
    return out


def _triggers(m):
    if getattr(m, "_crowd_trig", None) is not None:
        return m._crowd_trig
    C = m.C
    sma20, sma5 = rolling_mean(C, 20), rolling_mean(C, 5)
    hi10 = np.full_like(C, np.nan); lo10 = np.full_like(C, np.nan)
    for t in range(10, C.shape[1]):
        with np.errstate(all="ignore"):
            hi10[:, t] = np.nanmax(C[:, t - 10:t], axis=1)
            lo10[:, t] = np.nanmin(C[:, t - 10:t], axis=1)
    r1, r5, r21 = ret(C, 1), ret(C, 5), ret(C, 21)
    with np.errstate(invalid="ignore"):
        trig = {
            # the crowded SHORT side is losing its grip (price turning up)
            "up_cross20": (C > sma20) & (lag(C) <= lag(sma20)),
            "up_hi10": C > hi10,
            "up_bounce": (r5 > 0.03) & (lag(r21, 5) < -0.05),
            # the crowded LONG side is losing its grip (price turning down)
            "dn_cross5": (C < sma5) & (lag(C) >= lag(sma5)),
            "dn_lo10": C < lo10,
            "dn_2down": (r1 < 0) & (lag(r1) < 0),
        }
    m._crowd_trig = trig
    return trig


def _emit(m, mask, score, side, setup, bear=False):
    out = []
    ss, tt = np.nonzero(mask)
    for s, t in zip(ss, tt):
        if t < 260 or (bear and not bear_ok(m, t)):
            continue
        out.append(Event(int(t), int(s), side, float(score[s, t]), {"setup": setup}))
    return out


def crowded_short_squeeze(m, top=0.10, trigger="up_cross20", measure="dtc", bear=False):
    """BUY stocks whose shorts are crowded (days-to-cover in the top `top` share) once price turns up."""
    f = _features(m)
    liq = np.nan_to_num(f["advol20"]) >= 20e6
    rk = _xs_rank(m.short[measure], liq)
    with np.errstate(invalid="ignore"):
        mask = liq & (rk >= 1 - top) & _triggers(m)[trigger]
    return _emit(m, mask, m.short[measure], +1, f"squeeze_{measure}_{trigger}", bear)


def follow_the_shorts(m, top=0.10, trigger="dn_cross5", measure="dtc", bear=False):
    """SHORT crowded-short stocks once price turns down (the opposite bet: the short sellers are right)."""
    f = _features(m)
    liq = np.nan_to_num(f["advol20"]) >= 20e6
    rk = _xs_rank(m.short[measure], liq)
    with np.errstate(invalid="ignore"):
        mask = liq & (rk >= 1 - top) & _triggers(m)[trigger]
    return _emit(m, mask, m.short[measure], -1, f"follow_shorts_{measure}_{trigger}", bear)


def fade_crowded_long(m, top=0.05, trigger="dn_cross5", low_short=False, bear=False):
    """SHORT the biggest 21-day run-ups (a crowded long) once momentum weakens; low_short also needs
    days-to-cover in the bottom half (almost nobody betting against it)."""
    f = _features(m)
    liq = np.nan_to_num(f["advol20"]) >= 20e6
    r21 = f["r21"]
    rk = _xs_rank(r21, liq)
    with np.errstate(invalid="ignore"):
        mask = liq & (lag(rk) >= 1 - top) & _triggers(m)[trigger]   # crowded as of yesterday, turning today
        if low_short:
            mask &= _xs_rank(m.short["dtc"], liq) <= 0.5
    return _emit(m, mask, lag(r21), -1, f"fade_long_{trigger}{'_lowSI' if low_short else ''}", bear)
