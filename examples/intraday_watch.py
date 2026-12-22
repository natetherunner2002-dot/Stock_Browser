"""All-day market watch: free scans every 15 minutes, paid agents only when something is happening.

    python3 examples/intraday_watch.py --state data/daily                          # free: mock Cameron/Patrick
    python3 examples/intraday_watch.py --state data/daily --cameron grok --patrick claude --allow-spend
    python3 examples/intraday_watch.py --dry-run --ignore-hours                    # just list today's triggers

During market hours (9:45 AM to 3 PM New York for new rounds; scans keep logging until 4 PM):
  1. Clayton's scan, free: every S&P 500 / Nasdaq-100 stock's price right now (Alpaca snapshots) against its
     normal daily swing. Unusual moves are triggers (see predictors/intraday.py for the numbers).
  2. Breaking news, free: Dillon's Alpaca/Benzinga feed since the last run; a single-stock headline with a
     big-news word on a stock that is moving is a trigger.
  3. The best trigger that has not had a round today gets the full council: Cameron on X (Grok, paid),
     Clayton's stats, Taylor's proposal at today's price, Patrick (Claude, paid) and Matthew, the debate, the
     vote, Taylor's risk checks. It is saved with the morning's rounds. Its trade stays simulated (status
     "pending_simulated", which Taylor's Alpaca Paper pilot skips) unless --paper-eligible is given; then the
     pilot sees an approved buy exactly like a morning one and its own gates decide.

Money: a hard daily cap (--daily-cap, default $1.50) covers every paid call of the day, the 7:07 AM round
included (from costs.json). A round only starts if its worst case fits in what is left, and Claude's and
Grok's own caps are cut to that, so the day cannot go over. Also a month cap and at most --max-rounds paid
rounds a day.

After the close (--mode settle, the 6:15 PM run): today's all-day rounds are scored on today's close, filled
at the price they were decided at. Rounds with a paper trade wait until Taylor's pilot has recorded its fills.
"""
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import daily_round  # noqa: E402
from daily_round import State, run_cases  # noqa: E402
from predictors import callbook, coach, intraday, lessons  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, RoutedProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.council import BULL, STATS, RiskRules, Taylor  # noqa: E402
from predictors.dillon_news import reports_from_articles  # noqa: E402
from predictors import regimes  # noqa: E402
from predictors import report_feedback  # noqa: E402
from predictors.market_data import (BENCHMARK, AlpacaData, MarketDataError, _ny_date, close_time_utc,  # noqa: E402
                                    tickers_arg, universe)
from predictors.providers import get_provider  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402
from research import cameron_x  # noqa: E402


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def rounds_today(state, today):
    """Tickers that already had a round today (morning or all-day), and today's open simulated trades."""
    tickers, trades = set(), []
    for f in list(state.root.glob("pending/*.json")) + list(state.root.glob(f"settled/*/*.json")):
        rec = load_json(f, {})
        at = rec.get("decided_at") or ""
        if not at:
            continue
        try:
            day = _ny_date(datetime.fromisoformat(at.replace("Z", "+00:00")))
        except ValueError:
            continue
        if day != today:
            continue
        tickers.add((rec.get("case") or {}).get("ticker") or rec.get("ticker"))
        if rec.get("trade"):
            trades.append(rec["trade"])
    return tickers, trades


def scan(args, state, data, emit, now, log=print):
    today = _ny_date(now)
    window = intraday.market_window(now)
    if args.ignore_hours:
        window = "scan"
    daylog_path = state.root / "intraday" / f"{today}.json"
    daylog = load_json(daylog_path, {"day": today, "runs": [], "woken": []})
    run = {"at": intraday.utc_iso(now), "window": window, "triggers": [], "woken": [], "spend_usd": 0.0}

    tickers = tickers_arg(args.tickers) or universe(args.scan)
    bars = data.daily_closes(sorted(set(tickers + [BENCHMARK])), now=now)
    bars = {t: b[:-1] if b and b[-1][0] == today else b for t, b in bars.items()}  # after the close: today's bar
    snaps = data.snapshots(sorted(set(tickers + [BENCHMARK])))
    spy_snap = snaps.get(BENCHMARK) or {}
    if spy_snap.get("day") != today and not args.ignore_hours:
        log(f"Market closed today ({today}): no trades in the snapshot.")
        return 0, daylog, None
    moves = {t: intraday.move_of(bars.get(t), snaps.get(t), today) for t in tickers}
    good = {t: m for t, m in moves.items() if m}
    start = intraday.news_window_start(daylog.get("last_news_check"), now, timedelta(minutes=args.news_minutes))
    articles = data.news(tickers, start, now)
    hits = intraday.news_hits(articles, tickers)
    triggers = intraday.find_triggers(good, hits, move_sigma=args.move_sigma, move_min_pct=args.move_min_pct)
    daylog["last_news_check"] = intraday.utc_iso(now)
    run.update(scanned=len(good), headlines=len(articles), big_news=sorted(hits),
               triggers=[{k: c[k] for k in ("ticker", "kinds", "score", "why")} for c in triggers[:10]])
    log(f"Scanned {len(good)} of {len(tickers)} stocks at {intraday.ny_time(now):%H:%M} New York; "
        f"{len(articles)} new headline(s), {len(hits)} with big news; {len(triggers)} trigger(s).")
    for c in triggers[:8]:
        log(f"  {c['ticker']} [{'+'.join(c['kinds'])}] score {c['score']:g}: {c['why']}")

    done, trades = rounds_today(state, today)
    done |= set(daylog.get("woken", []))
    fresh = [c for c in triggers if c["ticker"] not in done]
    used = len(daylog.get("woken", []))
    room = max(0, min(args.max_per_run, args.max_rounds - used))
    picks = fresh[:room] if window == "scan" else []
    if window != "scan":
        log(f"No new paid rounds now ({window}).")
    elif not fresh:
        log("Nothing new worth waking the paid agents for.")
    elif not room:
        log(f"Already {used} all-day round(s) today (max {args.max_rounds}); not waking anyone.")
    if args.dry_run:
        log("Dry run: would wake " + (", ".join(c["ticker"] for c in picks) or "nobody") + ".")
        picks = []
    return picks, daylog, (run, bars, snaps, trades, daylog_path)


def wake(args, state, data, emit, now, picks, ctx, log=print):
    """The paid part: one council round per pick, each inside what is left of the daily cap."""
    run, bars, snaps, trades, _ = ctx
    today = _ny_date(now)
    store = lessons.load(state.root)
    card = report_feedback.load(state.root)
    spent_today, spent_month = intraday.costs_today(load_json(state.root / "costs.json", {}), today)
    budget = intraday.DayBudget(args.daily_cap, spent_today, args.month_cap, spent_month)
    paid_grok, paid_claude = args.cameron == "grok", args.patrick == "claude"
    worst = (args.grok_per_stock if paid_grok else 0.0) + (args.claude_per_round if paid_claude else 0.0)
    if paid_claude and coach.enabled():
        worst += args.coach_per_round
    log(f"Daily cap ${args.daily_cap:.2f}: ${spent_today:.4f} spent today, ${budget.left():.4f} left; "
        f"a round's worst case is ${worst:.2f}.")
    # The live account size from TAYLOR_BUDGET_USD etc., same as the morning round. Taylor() alone used the
    # $200 default: records carried budget_usd 200, so the paper pilot skipped JBL (2026-12-16, over budget).
    rules = RiskRules.from_env()
    taylor = Taylor(rules=rules, trades_today=len(trades), weights=callbook.live_weights(today),
                    cash_usd=rules.budget_usd - sum(t["qty"] * t["entry_usd"] for t in trades))
    taylor.shorts_today = sum(t.get("side") == "SELL" for t in trades)
    spy_price = (snaps.get(BENCHMARK) or {}).get("price_usd")
    code = 0
    for c in picks:
        t = c["ticker"]
        case = intraday.intraday_case(t, bars[t], c["move"], bars.get(BENCHMARK), spy_price, today)
        case["intraday"]["trigger"] = {k: c[k] for k in ("kinds", "score", "why", "headlines")}
        try:  # Dillon's headlines since the last close (free), the same reports the morning round uses
            arts = data.news([t], close_time_utc(case["as_of"]), now)
            case["research"] = reports_from_articles(arts, t)
        except MarketDataError as e:
            log(f"  Dillon: no headlines ({e})")
        if not budget.can_start(worst):
            log(f"{t}: not started, daily cap: ${budget.left():.4f} left, a round can cost up to ${worst:.2f}.")
            run["stopped"] = "daily cap"
            break
        who = STATS if "stats" in c["kinds"] else "Dillon"
        emit({"type": "note", "agent": who, "kind": "trigger", "symbol": t,
              "text": f"All-day watch: {c['why']}. Waking the council."})
        left = budget.left()
        grok_cap = min(args.grok_per_stock, left) if paid_grok else 0.0
        provider, claude = get_provider("mock"), None
        if paid_claude:
            claude = ClaudeProvider(effort=args.effort, allow_spend=args.allow_spend, emit=emit,
                                    max_tokens=args.max_tokens,
                                    cap=SpendCap(run_limit=min(args.claude_per_round, left - grok_cap),
                                                 total_limit=args.claude_total,
                                                 log_path=str(state.root / "intraday_claude_spend.jsonl")))
            provider = RoutedProvider({BULL: claude}, default=provider)
        helper = daily_round.make_coach_provider(args, state, "intraday_claude_spend.jsonl", args.coach_per_round)
        cam = None
        if args.cameron != "off":
            def cam(ticker):
                kw = {}
                if paid_grok:
                    kw = {"allow_spend": args.allow_spend,
                          "cap": cameron_x.SpendCap(run_limit=grok_cap, total_limit=args.grok_total,
                                                    reserve=min(0.08, grok_cap),
                                                    log_path=str(state.root / "intraday_grok_spend.jsonl"))}
                xp = cameron_x.get_x_provider(args.cameron, **kw)
                xp.lessons = report_feedback.join(lessons.prompt_block(store, "Cameron"),
                                                  report_feedback.prompt_block(card, "Cameron", today))
                return xp.report(ticker, days=1)
        try:
            if not hasattr(args, "_regime"):
                args._regime = regimes.block_for_data(data, "SPY", log=log)  # once per run, free
            rounds, costs, stopped = run_cases(args, state, [case], provider, emit, cam, log=log, store=store,
                                               taylor=taylor, benchmark=lambda case: spy_price,
                                               regime_note=args._regime[0], regime=args._regime[1],
                                               coach_provider=helper)
        except (SpendCapError, ClaudeError, MarketDataError) as e:
            rounds, costs, stopped = [], {"Cameron": 0.0}, str(e)
        for rec in rounds:
            if not args.paper_eligible:
                # Kept out of Taylor's Alpaca Paper pilot (it only takes status "pending"): Matthew is still the
                # mock stand-in on this code, so these trades stay simulated. Settled and scored all the same.
                rec["status"] = "pending_simulated"
                state.save_pending(rec)
        costs["Patrick"] = claude.cap.run_spent if claude else 0.0
        costs["Claude"] = helper.cap.run_spent if helper else 0.0
        state.add_costs(today, costs)
        spent = sum(costs.values())
        budget.add(spent)
        run["spend_usd"] = round(run["spend_usd"] + spent, 6)
        run["woken"].append({"ticker": t, "kinds": c["kinds"], "cost_usd": round(spent, 4),
                             "run_id": rounds[0]["run_id"] if rounds else None,
                             "trade_open": bool(rounds and rounds[0]["trade"]), "stopped": stopped})
        if stopped:
            log(stopped)
            code = 1
            break
    return code


def settle_evening(args, state, data, emit, now, log=print):
    """Score today's all-day rounds on today's close, filled at the price they were decided at."""
    ny = intraday.ny_time(now)
    paper = state.root / "paper"

    def ready(rec):
        if not rec.get("intraday"):
            return False
        if rec.get("trade") and not (paper / f"{rec['run_id']}.json").exists() and ny.hour < 18:
            return False  # Taylor's pilot may still be reconciling this one's fills
        return True

    waiting = [f for f in state.pending() if ready(load_json(f, {}))]
    if not waiting:
        log("Settle: no all-day rounds waiting.")
        return 0
    today = _ny_date(now)
    spent_today, spent_month = intraday.costs_today(load_json(state.root / "costs.json", {}), today)
    budget = intraday.DayBudget(args.daily_cap, spent_today, args.month_cap, spent_month)
    provider, claude = get_provider("mock"), None
    if args.patrick == "claude" and daily_round.paid_reviews():
        if budget.left() < 0.20:
            log(f"Settle: left for the morning round (only ${budget.left():.2f} of today's cap left for "
                "Patrick's reviews).")
            return 0
        claude = ClaudeProvider(effort=args.effort, allow_spend=args.allow_spend, emit=emit, max_tokens=args.max_tokens,
                                cap=SpendCap(run_limit=min(0.40, budget.left()), total_limit=args.claude_total,
                                             log_path=str(state.root / "intraday_claude_spend.jsonl")))
        provider = RoutedProvider({BULL: claude}, default=provider)
    try:
        daily_round.settle(state, data, provider, emit, log=log, now=now, only=ready)
    except (SpendCapError, ClaudeError) as e:
        log(f"Settle stopped: {e}")
    if claude:
        state.add_costs(today, {"Patrick": claude.cap.run_spent})
    state.ledger.verify()
    return 0


def main(argv=None, data=None, now=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", default="data/daily")
    ap.add_argument("--mode", choices=["auto", "scan", "settle"], default="auto",
                    help="auto: scan in market hours, settle after the close")
    ap.add_argument("--scan", choices=["nasdaq100", "sp500", "both"], default="both")
    ap.add_argument("--tickers", help="comma list instead of the index scan")
    ap.add_argument("--cameron", choices=["grok", "mock", "off"], default="mock")
    ap.add_argument("--patrick", choices=["claude", "mock"], default="mock")
    ap.add_argument("--debate-turns", type=int, default=3, choices=range(0, 4), metavar="0-3")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--daily-cap", type=float, default=1.50, help="USD: every paid call of the day, morning included")
    ap.add_argument("--month-cap", type=float, default=35.0, help="USD: same, for the calendar month")
    ap.add_argument("--max-rounds", type=int, default=4, help="paid all-day rounds per day")
    ap.add_argument("--max-per-run", type=int, default=1, help="paid rounds per 15-minute run")
    ap.add_argument("--grok-per-stock", type=float, default=0.15)
    ap.add_argument("--claude-per-round", type=float, default=0.30)
    ap.add_argument("--coach-per-round", type=float, default=0.15,
                    help="USD cap on Claude's final call per round (only asked when agents are failing)")
    ap.add_argument("--grok-total", type=float, default=20.0, help="USD cap on all-day Grok spend, all time")
    ap.add_argument("--claude-total", type=float, default=20.0, help="USD cap on all-day Claude spend, all time")
    ap.add_argument("--move-sigma", type=float, default=intraday.MOVE_SIGMA)
    ap.add_argument("--move-min-pct", type=float, default=intraday.MOVE_MIN_PCT)
    ap.add_argument("--news-minutes", type=int, default=90, help="news look-back when the last run is older")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--max-tokens", type=int, default=5000)
    ap.add_argument("--paper-eligible", action="store_true",
                    help="let Taylor's Alpaca Paper pilot see approved all-day trades (its own gates still apply); "
                         "off until Matthew runs on Drew's real model here")
    ap.add_argument("--dry-run", action="store_true", help="find triggers, wake nobody, save nothing")
    ap.add_argument("--ignore-hours", action="store_true", help="scan even outside market hours (testing)")
    ap.add_argument("--feed", default="iex")
    ap.add_argument("--pace", type=float, default=0.3)
    args = ap.parse_args(argv)

    now = now or datetime.now(timezone.utc)
    state = State(args.state)
    data = data or AlpacaData(feed=args.feed)
    sender = TowersSender(pace=args.pace)
    emit = sender if (sender.urls and not args.dry_run) else (lambda event: None)
    mode = args.mode
    if mode == "auto":
        w = intraday.market_window(now)
        mode = "settle" if w == "after" else "scan" if w in ("scan", "late") or args.ignore_hours else None
        if mode is None:
            print(f"Outside market hours ({w}); nothing to do.")
            return 0
    try:
        if mode == "settle":
            code = settle_evening(args, state, data, emit, now)
        else:
            picks, daylog, ctx = scan(args, state, data, emit, now)
            code = 0
            if ctx:
                run = ctx[0]
                if picks:
                    code = wake(args, state, data, emit, now, picks, ctx)
                    daylog["woken"] = daylog.get("woken", []) + [w["ticker"] for w in run["woken"]]
                daylog["runs"].append(run)
                if not args.dry_run:
                    ctx[4].parent.mkdir(parents=True, exist_ok=True)
                    ctx[4].write_text(json.dumps(daylog, indent=1))
                    state.ledger.verify()
                print(f"Paid spend this run: ${run['spend_usd']:.4f}.")
    except MarketDataError as e:
        print(f"Alpaca: {e}")
        return 1
    if sender.urls and not args.dry_run:
        print(f"Towers: {sender.accepted} of {sender.sent} events accepted")
    return code


if __name__ == "__main__":
    sys.exit(main())
