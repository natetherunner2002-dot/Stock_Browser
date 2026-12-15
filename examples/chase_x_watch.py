"""Chase's X watch run: one capped Grok x_search call over his ~20 accounts, checked posts saved and sent to his
tower, and (when bars are given) older notes scored against what the stocks then did. Paper notes only.

    python3 examples/chase_x_watch.py --store runs/chase                         # free: rescore only
    XAI_API_KEY=... python3 examples/chase_x_watch.py --store runs/chase --grok --allow-spend [--bars runs/bars.json.gz] [--send]

Files in --store: x_notes.json (every checked post + score), x_state.json (last run, posts sent to Towers),
chase_x_spend.jsonl (every paid call), x_report.md (scoreboard).
Caps: --run-limit per run, --week-limit over the last 7 days, --total-limit across all runs (from the spend log).
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research import chase_x  # noqa: E402
from research.cameron_x import GrokError, SpendCap, SpendCapError  # noqa: E402
from research import chase_x_reach, x_reach  # noqa: E402

ET = ZoneInfo("America/New_York")
HORIZONS = (1, 5)  # sessions


def load_json(p, default):
    return json.loads(Path(p).read_text()) if Path(p).exists() else default


def week_spent(log, now):
    total, cut = 0.0, now - timedelta(days=7)
    if not Path(log).exists():
        return 0.0
    for line in Path(log).read_text().splitlines():
        try:
            r = json.loads(line)
            if datetime.fromisoformat(r["at"].replace("Z", "+00:00")) >= cut:
                total += float(r["cost_usd"])
        except (ValueError, KeyError, TypeError):
            continue
    return total


def entry_index(dates, posted_at):
    """First session whose open came after the post: same day if posted before 9:30 AM ET, else the next one."""
    from predictors.signal_lab import reaction_index
    t = datetime.fromisoformat(posted_at.replace("Z", "+00:00")).astimezone(ET)
    before_open = (t.hour, t.minute) < (9, 30)
    return reaction_index(dates, t.date().isoformat(), after_close=not before_open)


def score(notes, m):
    """Fill each ticker's move from the next open to the close 1 and 5 sessions later, vs SPY, signed by direction."""
    import numpy as np
    last = len(m.dates) - 1
    for n in notes:
        e = entry_index(m.dates, n["posted_at"])
        if e is None:
            continue
        sign = {"up": 1, "down": -1}.get(n["direction"])
        res = n.setdefault("scores", {})
        for sym in n["tickers"]:
            i = m.si.get(sym)
            if i is None or not np.isfinite(m.O[i, e]):
                continue
            r = res.setdefault(sym, {"entry_day": m.dates[e]})
            for h in HORIZONS:
                x = e + h - 1
                if x > last or f"{h}d" in r or not np.isfinite(m.C[i, x]):
                    continue
                mv = m.C[i, x] / m.O[i, e] - 1
                spy = m.spy_C[x] / m.spy_O[e] - 1
                r[f"{h}d"] = round(mv * 100, 2)
                r[f"{h}d_vs_spy"] = round((mv - spy) * 100, 2)
                if sign:
                    r[f"{h}d_right"] = bool(sign * (mv - spy) > 0)
    return notes


def report(notes, spend_week, spend_all):
    lines = ["# Chase X watch (Trump, Elon and ~18 more accounts; paper notes only)", "",
             f"X spend (Grok, or Haiku judging Agent Reach posts): ${spend_week:.2f} in the last 7 days, ${spend_all:.2f} in all.", ""]
    for h in HORIZONS:
        calls = [r[f"{h}d_right"] for n in notes for r in n.get("scores", {}).values() if f"{h}d_right" in r]
        if calls:
            lines.append(f"Direction calls right after {h} session(s) (vs SPY): {sum(calls)}/{len(calls)} "
                         f"({100 * sum(calls) / len(calls):.0f}%).")
    if not any("scores" in n and n["scores"] for n in notes):
        lines.append("No scored notes yet.")
    lines += ["", "| posted (UTC) | who | tickers | call | impact | 1d vs SPY | 5d vs SPY | post |", "|---|---|---|---|---|---|---|---|"]
    for n in sorted(notes, key=lambda n: n["posted_at"], reverse=True)[:60]:
        sc = n.get("scores", {})
        d1 = " ".join(f"{s} {v['1d_vs_spy']:+.1f}%" for s, v in sc.items() if "1d_vs_spy" in v) or "-"
        d5 = " ".join(f"{s} {v['5d_vs_spy']:+.1f}%" for s, v in sc.items() if "5d_vs_spy" in v) or "-"
        lines.append(f"| {n['posted_at'][:16]} | @{n['author']} | {', '.join(n['tickers']) or ', '.join(n['sectors']) or '-'} | "
                     f"{n['direction']} | {n['impact']} | {d1} | {d5} | [link]({n['url']}) |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", default="runs/chase")
    ap.add_argument("--grok", action="store_true", help="make the paid Grok call (also needs --allow-spend)")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--bars", help="bars.json.gz to score older notes (free)")
    ap.add_argument("--send", action="store_true", help="send new posts to Agent Towers (TOWERS_URL)")
    ap.add_argument("--days", type=int, default=1, help="days back to search (1-3)")
    ap.add_argument("--run-limit", type=float, default=0.40)
    ap.add_argument("--week-limit", type=float, default=3.00)
    ap.add_argument("--total-limit", type=float, default=20.00)
    ap.add_argument("--model")
    a = ap.parse_args(argv)
    store = Path(a.store)
    store.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    log = store / "chase_x_spend.jsonl"
    notes = load_json(store / "x_notes.json", [])
    state = load_json(store / "x_state.json", {"last_run": None, "sent": []})
    have = {n["id"] for n in notes}
    status = 0

    new = []
    if a.grok:
        cap = SpendCap(run_limit=a.run_limit, total_limit=a.total_limit, reserve=0.30, log_path=str(log))
        wk = week_spent(log, now)
        if wk + cap.reserve > a.week_limit:
            print(f"Skipped Grok: ${wk:.2f} spent in the last 7 days, weekly cap ${a.week_limit:.2f}.")
        else:
            prov = chase_x.GrokChaseX(chase_x.load_accounts(), cap=cap, allow_spend=a.allow_spend, model=a.model)
            since = None
            if state.get("last_run"):  # overlap 2 h so nothing falls between runs; ids dedupe the rest
                since = datetime.fromisoformat(state["last_run"].replace("Z", "+00:00")) - timedelta(hours=2)
            window = chase_x.window_for(now, max(1, min(3, a.days)))
            scan = None
            if x_reach.x_source() == "reach":  # free fetch + cheap Haiku judge first; Grok only if that fails
                try:
                    scan = chase_x_reach.ReachChaseX(prov.accounts, chase_x_reach.HaikuJudge(
                        cap, allow_spend=a.allow_spend)).scan(window, since=since)
                    print(f"Agent Reach: {scan.get('fetched', 0)} posts fetched, judged by {scan['model']}.")
                except Exception as e:  # noqa: BLE001 - any failure here just means Grok does the run
                    print(f"Agent Reach failed ({type(e).__name__}: {str(e)[:200]}); using Grok.")
            try:
                if scan is None:
                    scan = prov.scan(window, since=since)
            except (SpendCapError, GrokError, ValueError) as e:
                print(f"Grok call stopped: {e}")
                status = 1
            else:
                for p in scan["posts"]:
                    if p["id"] not in have:
                        p["seen_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                        notes.append(p)
                        new.append(p)
                        have.add(p["id"])
                state["last_run"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                state["last_summary"] = scan["summary"]
                print(f"{'Grok' if 'Grok' in scan.get('source', '') else 'Chase'}: {len(scan['posts'])} checked posts ({len(new)} new), dropped {scan['dropped'] or 'none'}, "
                      f"${scan['cost_usd']:.4f}. {scan['summary']}")
                for p in new:
                    print(f"  @{p['author']} {p['posted_at']} {p['tickers'] or p['sectors']} {p['direction']}/"
                          f"{p['impact']}: {p['claim']}")

    if a.bars:
        from predictors.signal_lab import Market
        score(notes, Market.load(a.bars))

    sent = set(state.get("sent", []))
    evs = [n for n in notes if n["id"] not in sent and n in new]
    if a.send and evs and os.environ.get("TOWERS_URL"):
        from predictors.towers import TowersSender
        snd = TowersSender()
        for n in evs:
            snd(chase_x.to_event(n))
            sent.add(n["id"])
        print(f"Towers: {snd.accepted}/{snd.sent} accepted {snd.errors[:3]}")
    elif evs:
        print(f"Towers: {len(evs)} posts not sent (use --send with TOWERS_URL)")
    state["sent"] = sorted(sent)[-2000:]

    cap_all = SpendCap(log_path=str(log)).total_spent()
    (store / "x_notes.json").write_text(json.dumps(notes, indent=1))
    (store / "x_state.json").write_text(json.dumps(state, indent=1))
    (store / "x_report.md").write_text(report(notes, week_spent(log, now), cap_all))
    return status


if __name__ == "__main__":
    sys.exit(main())
