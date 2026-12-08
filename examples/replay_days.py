"""Watch the agents trade a past day on the towers, played back at a chosen speed (default 2x real time).

    python3 examples/replay_days.py --pick 0 --of 2 --patrick claude --allow-spend --speed 2   # paid (capped)
    python3 examples/replay_days.py --day 2026-12-04 --speed 600                              # free, fast

For one past trading day D (default: the older of the last two finished sessions, --pick 0 --of 2):
  1. Before the open: the scan picks the top 3 stocks from the S&P 500 + Nasdaq-100 using closes up to the
     previous session only; Dillon brings that session's headlines (free); Clayton forecasts (free);
     Taylor proposes; Patrick (Claude, paid, capped) argues the bull case; Matthew is the free stand-in
     (his real model is Drew's); the gate and the vote decide. A leak audit runs before any paid call.
     Cameron is off: X search returned posts from after the decision day in earlier replays.
  2. For comparison, Taylor's tower also shows the backtest rule's trade on each stock Clayton calls
     (stats only, no council vote), clearly labelled, so you can see what the backtest measures.
  3. The session plays out on 5-minute bars: trades open white at the open, progress notes every 30
     market minutes, the 5% stop is checked on every bar, and each trade closes 25 minutes before the
     bell, green or red. One 5-minute bar takes 300/speed seconds (2x: a day takes about 3 hours 15 min).
Nothing is ordered anywhere; all trades are simulated.
"""
import argparse
import sys
import time
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.hard_case import leak_audit  # noqa: E402
from predictors import lessons  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, RoutedProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BULL, TAYLOR, Taylor, council_agents, run_council_round  # noqa: E402
from predictors.ledger import Ledger  # noqa: E402
from predictors.market_data import BENCHMARK, AlpacaData, MarketDataError, alpaca_cases, close_time_utc  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402

EXIT_BEFORE_CLOSE_MIN = 25
PROGRESS_EVERY_MIN = 30


def sessions(data, n=10):
    return [d for d, _ in data.daily_closes([BENCHMARK], days=n)[BENCHMARK]]


def intraday(data, symbols, day):
    """{symbol: [(HH:MM New York, o, h, l, c), ...]} 5-minute bars for the regular session of `day`."""
    close = close_time_utc(day)
    start = close - timedelta(hours=6, minutes=30)
    params = {"symbols": ",".join(symbols), "timeframe": "5Min", "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "end": close.strftime("%Y-%m-%dT%H:%M:%SZ"), "adjustment": "all", "feed": data.feed, "limit": 10000}
    out = {s: [] for s in symbols}
    while True:
        page = data._get(params)
        for sym, bars in (page.get("bars") or {}).items():
            for b in bars:
                mins = int((close - _utc(b["t"])).total_seconds() // 60)
                hhmm = (16 * 60 - mins)
                out[sym].append((f"{hhmm // 60:02d}:{hhmm % 60:02d}", b["o"], b["h"], b["l"], b["c"]))
        if not page.get("next_page_token"):
            break
        params["page_token"] = page["next_page_token"]
    return {s: sorted(v) for s, v in out.items()}


def _utc(t):
    from datetime import datetime
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--day", help="trading day to replay (YYYY-MM-DD); default from --pick/--of")
    ap.add_argument("--pick", type=int, default=0, help="which of the last --of finished sessions (0 = oldest)")
    ap.add_argument("--of", type=int, default=2)
    ap.add_argument("--speed", type=float, default=2.0, help="playback speed vs real time (2 = double speed)")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--patrick", choices=["mock", "claude"], default="mock")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--claude-limit", type=float, default=0.40)
    ap.add_argument("--feed", default="sip")
    ap.add_argument("--pace", type=float, default=1.5, help="seconds between the pre-market events")
    a = ap.parse_args(argv)
    data = AlpacaData(feed=a.feed)
    days = sessions(data)
    day = a.day or days[-a.of + a.pick]
    if day not in days[1:]:
        print(f"{day} is not one of the recent finished sessions: {', '.join(days)}")
        return 1
    prev = days[days.index(day) - 1]
    sender = TowersSender(pace=a.pace)
    emit = sender if sender.urls else (lambda e: print(f"  [towers] {e.get('agent')}: "
                                                       f"{e.get('text') or e.get('call') or e.get('status') or e.get('type')}"))
    bar_secs = 300 / a.speed
    emit({"type": "note", "agent": TAYLOR, "kind": "replay",
          "text": f"REPLAY of {day} at {a.speed:g}x speed (decisions use data up to the {prev} close only). "
                  f"Simulated trades, nothing is ordered."})

    # 1. Before the open: scan, research, council.
    cases = alpaca_cases(scan="both", top=a.top, news=True, data=data, decide_on=prev, log=print)
    provider = get_provider("mock")
    claude = None
    if a.patrick == "claude":
        claude = ClaudeProvider(effort="high", allow_spend=a.allow_spend, emit=emit, max_tokens=5000,
                                cap=SpendCap(run_limit=a.claude_limit, total_limit=a.claude_limit,
                                             log_path="runs/replay_spend.jsonl"))
        provider = RoutedProvider({BULL: claude}, default=provider)
    taylor, ledger, open_trades = Taylor(), Ledger("runs/replay_ledger.jsonl"), []
    for case in cases:
        problems, _ = leak_audit(case)
        if problems:
            print(f"{case['ticker']}: leak audit failed, skipped: {'; '.join(problems)}")
            continue
        case.pop("outcome")
        bull, bear, clayton = council_agents(provider)
        bull.lessons = lessons.backtest_block(BULL)
        try:
            rec = run_council_round(case, provider, ledger, emit, run_id=f"replay-{day}-{case['ticker']}",
                                    taylor=taylor, defer_outcome=True, agents=(bull, bear, clayton))
        except (SpendCapError, ClaudeError) as e:
            print(f"Stopped before {case['ticker']}: {e}")
            break
        p, s = rec["proposal"], rec["stats"]
        print(f"{case['ticker']}: {len(case['research'])} headline(s); Clayton {s['action']} "
              f"{s['expected_return_pct']:+.2f}%; " + ("no proposal" if not p else
              f"Taylor {p['side']}; gate {', '.join(n for n, g in rec['gate'].items() if g['worth_voting']) or 'none'}; "
              f"{'COUNCIL TRADE' if rec['trade'] else 'no council trade'}"))
        if rec["trade"]:
            open_trades.append({"id": rec["trade"]["id"], "symbol": p["symbol"], "side": p["side"],
                                "qty": p["qty"], "label": "Council trade"})
        if p and s["action"] != "abstain":
            tid = f"replay-{day}-{p['symbol']}-rule"
            emit({"agent": TAYLOR, "id": tid, "status": "open", "symbol": p["symbol"], "side": p["side"],
                  "qty": p["qty"], "reason": f"BACKTEST RULE, for comparison (no council vote): Clayton calls "
                                             f"{s['action']} {s['expected_return_pct']:+.2f}%, Taylor follows it."})
            open_trades.append({"id": tid, "symbol": p["symbol"], "side": p["side"], "qty": p["qty"],
                                "label": "Backtest rule"})

    # 2. The session, bar by bar.
    if not open_trades:
        emit({"type": "note", "agent": TAYLOR, "kind": "replay",
              "text": f"{day}: no trades to play out (the council passed and Clayton made no calls)."})
        print("No trades to play out.")
    else:
        bars = intraday(data, sorted({t["symbol"] for t in open_trades}), day)
        last_bar = f"{(16 * 60 - EXIT_BEFORE_CLOSE_MIN - 5) // 60:02d}:{(16 * 60 - EXIT_BEFORE_CLOSE_MIN - 5) % 60:02d}"
        for t in open_trades:
            b = bars.get(t["symbol"]) or []
            if not b:
                t["done"] = True
                emit({"agent": TAYLOR, "id": t["id"], "status": "canceled"})
                continue
            t["fill"] = b[0][1]
            t["stop"] = t["fill"] * (0.95 if t["side"] == "BUY" else 1.05)
        times = sorted({x[0] for t in open_trades for x in bars.get(t["symbol"], []) if x[0] <= last_bar})
        print(f"Playing {len(times)} five-minute bars, {bar_secs:g}s each")
        for i, hhmm in enumerate(times):
            time.sleep(bar_secs)
            progress = []
            for t in open_trades:
                if t.get("done"):
                    continue
                bar = next((x for x in bars[t["symbol"]] if x[0] == hhmm), None)
                if not bar:
                    continue
                sign = 1 if t["side"] == "BUY" else -1
                stopped = bar[3] <= t["stop"] if sign > 0 else bar[2] >= t["stop"]
                px = t["stop"] if stopped else bar[4]
                pct = (px / t["fill"] - 1) * 100 * sign
                t["last_pct"] = pct
                if stopped or hhmm == last_bar:
                    t["done"] = True
                    why = "stop-loss hit" if stopped else f"sold {EXIT_BEFORE_CLOSE_MIN} min before the close"
                    emit({"agent": TAYLOR, "id": t["id"], "status": "closed",
                          "pnl": round((px - t["fill"]) * sign * t["qty"], 2),
                          "feedback": f"{t['label']}: {t['side']} {t['symbol']} filled ${t['fill']:.2f} at the open, "
                                      f"{why} at {hhmm} ${px:.2f} ({pct:+.2f}%)."})
                    print(f"  {hhmm} {t['label']} {t['side']} {t['symbol']} closed {pct:+.2f}% ({why})")
                else:
                    progress.append(f"{t['symbol']} {pct:+.2f}%")
            minute = int(hhmm[:2]) * 60 + int(hhmm[3:])
            if progress and (minute - 570) % PROGRESS_EVERY_MIN == 0 and minute > 570:
                emit({"type": "note", "agent": TAYLOR, "kind": "replay",
                      "text": f"{day} {hhmm} New York: " + ", ".join(progress)})
    spent = claude.cap.run_spent if claude else 0.0
    print(f"Claude spend: ${spent:.4f}")
    if sender.urls:
        print(f"Towers: {sender.accepted} of {sender.sent} events accepted"
              + (f"; errors: {sorted(set(sender.errors))[:3]}" if sender.errors else ""))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except MarketDataError as e:
        print(f"Alpaca: {e}")
        sys.exit(1)
