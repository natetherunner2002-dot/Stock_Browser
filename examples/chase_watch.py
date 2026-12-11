"""Chase's daily paper watch: new Congress "2+ members bought it" signals become paper picks, scored a month
later against SPY. Paper only: no orders, no AI calls, free.

    python3 examples/chase_watch.py runs/bars.json.gz --store runs/chase [--csv file] [--send]

State in --store: picks.json (every pick, open or closed), sent.json (Towers event ids already sent),
report.md (scoreboard). Only signals decided on or after --start count (the backtest saw no returns after 2026-12-07).
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from predictors import chase  # noqa: E402
from predictors.signal_lab import Market, reaction_index  # noqa: E402

STAKE = 600.0  # paper dollars a pick ($12k split 20 ways, as in the backtest)
SLOTS = 20
SLIP = 5 / 1e4


def load_json(p, default):
    return json.loads(Path(p).read_text()) if Path(p).exists() else default


def run(m, rows, picks, start, today=None):
    """Updates picks in place; returns (new picks, newly opened, newly closed)."""
    last = len(m.dates) - 1
    have = {p["id"] for p in picks}
    new = []
    for s in sorted(chase.cluster_signals(rows), key=lambda s: s["filed"]):
        if s["sym"] not in m.si:
            continue
        t = reaction_index(m.dates, s["filed"], after_close=True)
        decided = m.dates[t] if t is not None else None
        if decided is None:  # the session after the filing has not closed yet
            continue
        if decided < start:
            continue
        pid = f"chase-{s['sym']}-{decided}"
        if pid in have:
            continue
        busy = [p for p in picks if p["status"] in ("waiting", "open")]
        if any(p["symbol"] == s["sym"] for p in busy) or len(busy) >= SLOTS:
            continue  # like the backtest: one position per stock, at most 20 at a time
        have.add(pid)
        p = {"id": pid, "symbol": s["sym"], "decided": decided, "filed": s["filed"], "traded": s["traded"],
             "member": s["who"], "with": s["with"], "amount": s["amount"], "link": s["link"],
             "status": "waiting", "hold": chase.HOLD}
        picks.append(p)
        new.append(p)
    opened, closed = [], []
    for p in picks:
        i, t = m.si.get(p["symbol"]), m.ix.get(p["decided"])
        if i is None or t is None:
            continue
        if p["status"] == "waiting" and t + 1 <= last and np.isfinite(m.O[i, t + 1]):
            p.update(status="open", entry_day=m.dates[t + 1], entry=round(float(m.O[i, t + 1] * (1 + SLIP)), 4),
                     spy_entry=round(float(m.spy_O[t + 1]), 4))
            opened.append(p)
        if p["status"] == "open":
            e = m.ix[p["entry_day"]]
            x = e + p["hold"] - 1
            c = m.C[i, min(x, last)]
            if np.isfinite(c):
                ret = c * (1 - SLIP) / p["entry"] - 1
                spy = m.spy_C[min(x, last)] / p["spy_entry"] - 1
                p.update(mark_day=m.dates[min(x, last)], ret_pct=round(ret * 100, 2), spy_pct=round(spy * 100, 2),
                         pnl=round(STAKE * ret, 2))
                if x <= last:
                    p.update(status="win" if ret > 0 else "loss", exit_day=m.dates[x])
                    closed.append(p)
    return new, opened, closed


def towers_events(p, kind):
    who = p["member"] + (" + " + ", ".join(p["with"]) if p["with"] else "")
    if kind == "new":
        return {"type": "research", "agent": "Chase", "id": p["id"] + "-r", "source": "Congress filings",
                "summary": f"{who} bought {p['symbol']} (filed {p['filed']}). 2+ members within 30 days: paper pick.",
                "symbols": [p["symbol"]], "uncertainty": "Disclosed weeks after the trade; tested on 11 months only.",
                "links": [p["link"]] if p["link"].startswith("https://") else [], "to": ["Patrick", "Matthew"]}
    if kind == "open":
        return {"agent": "Chase", "id": p["id"], "status": "open", "symbol": p["symbol"], "side": "BUY",
                "qty": None, "reason": f"Paper pick only, no order. {who} bought {p['symbol']}; "
                f"Chase follows clusters of Congress buys for {p['hold']} sessions (${STAKE:.0f} paper)."}
    return {"agent": "Chase", "id": p["id"], "status": "closed", "pnl": p["pnl"],
            "feedback": f"{p['symbol']} {p['ret_pct']:+.2f}% vs SPY {p['spy_pct']:+.2f}% over {p['hold']} sessions (paper)."}


def report(picks):
    done = [p for p in picks if p["status"] in ("win", "loss")]
    live = [p for p in picks if p["status"] == "open"]
    lines = ["# Chase paper watch (Congress 2+ member buys, hold 21 sessions, paper only)", ""]
    if done:
        r = np.array([p["ret_pct"] for p in done]); s = np.array([p["spy_pct"] for p in done])
        lines.append(f"Closed {len(done)}: avg {r.mean():+.2f}% vs SPY {s.mean():+.2f}% (beat SPY in "
                     f"{(r > s).mean() * 100:.0f}%), paper P&L ${sum(p['pnl'] for p in done):+,.2f}")
    else:
        lines.append("Closed: none yet (first results about a month after the first pick).")
    lines.append(f"Open {len(live)}, waiting {sum(p['status'] == 'waiting' for p in picks)}.")
    lines += ["", "| pick | member(s) | entry | status | return | SPY |", "|---|---|---|---|---|---|"]
    for p in sorted(picks, key=lambda p: p["decided"], reverse=True):
        lines.append(f"| {p['symbol']} | {p['member']} + {', '.join(p['with'])} | {p.get('entry_day', '-')} | "
                     f"{p['status']} | {p.get('ret_pct', '-')} | {p.get('spy_pct', '-')} |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bars")
    ap.add_argument("--store", default="runs/chase")
    ap.add_argument("--csv", help="read the Congress trades CSV from a file instead of downloading it")
    ap.add_argument("--start", default="2026-12-07", help="first decision day that counts; the backtest saw no returns after 2026-12-07")
    ap.add_argument("--send", action="store_true", help="send new events to Agent Towers (TOWERS_URL)")
    a = ap.parse_args()
    store = Path(a.store)
    store.mkdir(parents=True, exist_ok=True)
    m = Market.load(a.bars)
    text = Path(a.csv).read_text() if a.csv else chase.fetch_csv()
    rows = chase.purchases(text)
    picks = load_json(store / "picks.json", [])
    new, opened, closed = run(m, rows, picks, a.start)
    print(f"{len(rows)} Congress stock buys; {len(new)} new picks, {len(opened)} opened, {len(closed)} closed; "
          f"bars to {m.dates[-1]}")
    sent = set(load_json(store / "sent.json", []))
    evs = []
    for p in picks:
        for kind, key, ok in (("new", p["id"] + "-r", True), ("open", p["id"] + "-o", p["status"] != "waiting"),
                              ("close", p["id"] + "-c", p["status"] in ("win", "loss"))):
            if ok and key not in sent:
                evs.append((key, towers_events(p, kind)))
    if a.send and evs and os.environ.get("TOWERS_URL"):
        from predictors.towers import TowersSender
        snd = TowersSender()
        for key, ev in evs:
            snd(ev)
            sent.add(key)
        print(f"Towers: {snd.accepted}/{snd.sent} accepted {snd.errors[:3]}")
    else:
        print(f"Towers: {len(evs)} events not sent (use --send with TOWERS_URL)")
    (store / "picks.json").write_text(json.dumps(picks, indent=1))
    (store / "sent.json").write_text(json.dumps(sorted(sent)))
    (store / "report.md").write_text(report(picks))
    with open(store / "events.jsonl", "w") as f:
        for _, ev in evs:
            f.write(json.dumps(ev) + "\n")


if __name__ == "__main__":
    main()
