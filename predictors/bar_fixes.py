"""Fixes for known bad daily bars from Alpaca, applied whenever bars are loaded (signal lab, backtests, Chase).

Found 2026-12-11 while testing Chase's congress-trade signal:
    AZN  2026-02-02  AstraZeneca swapped its US ADRs for ordinary shares (2 ADRs = 1 share). Alpaca's
                     "adjusted" history did not adjust for it, so the price "doubled" overnight. Older bars
                     are scaled to the new share (prices x2, volume /2).
    IP   2026-12-04  a bar with a negative close (-42.73). Any bar with a price <= 0 is dropped.
Checked and real, left alone: MRNA +176% on 2026-08-19 (melanoma vaccine trial), SATS/ECHO +70% on 2025-08-26
(spectrum sale).
"""
from __future__ import annotations

# symbol: [(first day on the new share basis, how many old units make one new unit)]
SHARE_CHANGES = {"AZN": [("2026-02-02", 2.0)]}


def clean_bars(bars: dict) -> tuple[dict, list[str]]:
    """Returns (fixed bars, notes). Bars are {SYM: [[day, o, h, l, c, v], ...]} oldest first; not modified in place."""
    out, notes = {}, []
    for sym, rows in bars.items():
        good = [r for r in rows if min(r[1:5]) > 0]
        if len(good) != len(rows):
            notes.append(f"{sym}: dropped {len(rows) - len(good)} bar(s) with a price <= 0")
        for day, k in SHARE_CHANGES.get(sym, []):
            if good and good[0][0] < day <= good[-1][0]:
                good = [[r[0], *(x * k for x in r[1:5]), int(r[5] / k)] if r[0] < day else r for r in good]
                notes.append(f"{sym}: bars before {day} scaled x{k:g} (share change)")
        out[sym] = good
    return out, notes
