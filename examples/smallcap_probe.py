"""Free facts behind the small-company rules: how many qualify, how many file each week, and what they cost to trade
(quoted spreads at 11 AM and 2 PM New York on recent days). No model, no orders."""
import random
import statistics as st
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors import filings, smallcaps as sc  # noqa: E402
from predictors.market_data import AlpacaData  # noqa: E402

QUOTES = "https://data.alpaca.markets/v2/stocks/quotes"
edgar, data = filings.Edgar(), AlpacaData()
now = datetime.now(timezone.utc)
names, count = sc.listed(edgar), sc.shares(edgar, now.strftime("%Y-%m-%d"))
known = {c: t for c, t in names.items() if c in count}
print(f"listed outside the big indexes: {len(names)}, with a share count: {len(known)}")
bars = data.daily_bars(sorted(known.values()), days=260, feed="sip")
why = {c: sc.why_not(bars.get(t) or [], count[c]) for c, t in known.items()}
print("rules:", Counter(v or "QUALIFIES" for v in why.values()))
small = {c: known[c] for c, v in why.items() if v is None}
for start in ("2026-08-03", "2026-11-02", "2026-12-07", "2026-12-14", "2026-01-12", "2026-02-23"):
    n, days = Counter(), 0
    for k in range(5):
        f = sc.filers(edgar, (datetime.fromisoformat(start) + timedelta(days=k)).strftime("%Y-%m-%d"))
        if f is not None:
            days += 1
            for c, forms in f.items():
                if c in small:
                    n.update(forms)
    print(f"week of {start}: {days} days, {dict(n)}")
tiers = ((1e6, 3e6), (3e6, 10e6), (10e6, 30e6), (30e6, 1e12))
rng = random.Random(1)
for lo, hi in tiers:
    group = sorted(t for t in small.values() if lo <= sc.dollars(bars[t]) < hi)
    out = []
    pick = rng.sample(group, min(20, len(group)))
    for day in ("2026-12-15", "2026-12-18"):
        for hour in (16, 19):
            t0 = datetime.fromisoformat(f"{day}T{hour}:00:00+00:00")
            for s in pick:
                page = data._get({"symbols": s, "start": t0.strftime("%Y-%m-%dT%H:%M:%SZ"), "limit": 200, "feed": "sip",
                                  "end": (t0 + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")}, url=QUOTES)
                q = [(x["ap"] - x["bp"]) / ((x["ap"] + x["bp"]) / 2) * 100 for x in (page.get("quotes") or {}).get(s, [])
                     if x["bp"] > 0 and x["ap"] > x["bp"]]
                if q:
                    out.append(st.median(q))
    out.sort()
    if out:
        print(f"${lo / 1e6:g}M-${hi / 1e6:g}M a day: {len(group)} stocks, spread median {st.median(out):.2f}%, "
              f"75th {out[len(out) * 3 // 4]:.2f}%, 90th {out[len(out) * 9 // 10]:.2f}% ({len(out)} samples)")
