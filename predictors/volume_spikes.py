"""Unusual-volume signals (study 2026-12-10, from a "12 bot crypto desk" reel whose volume-flow bot buys on
volume spikes). Each function returns Events decided at a day's close from data up to that close only, so the
signal lab's simulate() can replay them (entry at the next open).

Volume is "unusual" when today's shares traded are a multiple of the last 20 days' average (vratio, through
yesterday) or a z-score of log volume against the last 60 days (vz). What the price did on the spike day
decides the trade:

    up          spike on an up day that closed in the top half of its range -> buy (follow the buyers)
    strong      spike on a big up day vs the market (>= 1 volatility) closing near the high -> buy
    quiet       spike while the price barely moved vs the market (|move| < 0.5 vol), closed >= open -> buy
                ("someone big is quietly accumulating")
    climax      spike on a big down day (<= -2 vol) that closed off its low -> buy (capitulation bounce)
    down_short  spike on a down day vs the market closing near the low -> short (follow the sellers)
    dryup       volume had dried up (20-day avg < 80% of 100-day avg), then a spike and a 20-day closing high
    build       three heavy days in a row (3-day avg >= k x the 50-day avg) and up over those 3 days -> buy
    rank        each day, the N biggest up-day volume spikes only
"""
from __future__ import annotations

import numpy as np

from .signal_lab import Event, lag, rolling_max, rolling_mean, rolling_std
from .signals import _features, regime_ok

KINDS = ("up", "strong", "quiet", "climax", "down_short", "dryup", "build")


def vol_features(m):
    if getattr(m, "_vfeat", None) is not None:
        return m._vfeat
    f = _features(m)
    V = np.where(np.isfinite(m.V) & (m.V > 0), m.V, np.nan)
    lv = np.log(V)
    mu, sd = lag(rolling_mean(lv, 60), 1), lag(rolling_std(lv, 60), 1)
    v = {
        "vz": (lv - mu) / np.where(sd > 0, sd, np.nan),
        "dry": lag(rolling_mean(V, 20), 1) / lag(rolling_mean(V, 100), 1),
        "hi20": lag(rolling_max(m.C, 20), 1),
        "v3": rolling_mean(V, 3) / lag(rolling_mean(V, 50), 3),
        "r3": m.C / lag(m.C, 3) - 1,
    }
    m._vfeat = v
    return v


def spikes(m, kind="up", k=3.0, measure="ratio", filt="none", top=None):
    """Events for one kind of volume spike. k is the volume multiple (measure "ratio") or z-score ("z").
    filt: none | regime (SPY above its 200-day avg) | trend (stock above its 50-day avg) | nogap (skip gaps
    of 4%+ so it does not just re-find gap-and-go)."""
    f, v = _features(m), vol_features(m)
    with np.errstate(all="ignore"):
        heavy = (f["vratio"] >= k) if measure == "ratio" else (v["vz"] >= k)
        a, pos, up = f["abn1"], f["rng_pos"], m.C >= m.O
        side, score = +1, f["vratio"]
        if kind == "up":
            mask = heavy & (f["r1"] > 0) & (pos >= 0.5)
        elif kind == "strong":
            mask = heavy & (a >= 1.0) & (pos >= 0.7)
            score = a
        elif kind == "quiet":
            mask = heavy & (np.abs(a) < 0.5) & up
        elif kind == "climax":
            mask = heavy & (a <= -2.0) & (pos >= 0.3)
            score = -a
        elif kind == "down_short":
            mask = heavy & (a <= -1.0) & (pos <= 0.3)
            side, score = -1, -a
        elif kind == "dryup":
            mask = heavy & (v["dry"] < 0.8) & (m.C > v["hi20"])
        elif kind == "build":
            mask = (v["v3"] >= k / 1.5) & (v["r3"] > 0) & (f["r1"] > 0)
            score = v["v3"]
        else:
            raise ValueError(kind)
        mask = mask & (f["advol20"] >= 20e6)
        if filt == "trend":
            mask = mask & (m.C > f["sma50"])
        if filt == "nogap":
            mask = mask & (np.abs(f["gap"]) < 0.04)
    mask = np.nan_to_num(mask, nan=0).astype(bool)
    out = []
    ss, tt = np.nonzero(mask)
    for s, t in zip(ss, tt):
        if t < 260:
            continue
        if filt == "regime" and not regime_ok(m, t, "sma200"):
            continue
        sc = score[s, t]
        out.append(Event(int(t), int(s), side, float(sc) if np.isfinite(sc) else 0.0,
                         {"setup": f"vol_{kind}", "vratio": round(float(f["vratio"][s, t]), 2)}))
    if top:
        by_t = {}
        for e in out:
            by_t.setdefault(e.t, []).append(e)
        out = [e for evs in by_t.values() for e in sorted(evs, key=lambda e: -e.score)[:top]]
    return out
