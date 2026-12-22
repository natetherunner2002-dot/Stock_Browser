"""The daily pre-market round on real data: settle yesterday's calls, then make today's.

    python3 examples/daily_round.py --scan both --top 3 --cameron grok --patrick claude --allow-spend   # paid, capped
    python3 examples/daily_round.py --tickers NVDA,AAPL                       # free: mock Cameron and Patrick
    python3 examples/daily_round.py --settle-only                             # free unless Patrick reviews on Claude

Each morning, before the market opens:
  1. Settle: every pending round whose next session has closed gets its outcome. Taylor's simulated trade
     is filled at that session's OPEN (the decision was made before the open, so the overnight gap is not
     counted as skill) and scored on its close. Everyone reviews their call; the tower turns green or red.
  2. Decide (weekdays): scan the S&P 500 and Nasdaq-100 with Alpaca's daily closes (free), keep the --top
     most promising, attach Dillon's overnight headlines (free), have Cameron search X on Grok (paid, top
     picks only), then the council round: Clayton's stats, Taylor's proposal, Patrick (bull, Claude) and
     Matthew (bear, free mock stand-in until Drew's model is ready), the gate, the vote, Taylor's risk
     checks. The round stays open (white tower) until it is settled the next morning.

  1b. Learn (free): rebuild the lessons memory from settled rounds. Patrick, Cameron and OpenAI Matthew
     read their active lessons; Clayton uses his re-tuned call threshold.

Everything is kept in --state (committed to the daily-rounds branch by the workflow): pending/ and
settled/ rounds, days/<date>.json summaries, the hash-chained ledger, both spend logs and costs.json.
No orders are placed anywhere: the trades are simulated.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors.claude_provider import ClaudeError, ClaudeProvider, RoutedProvider, SpendCap, SpendCapError  # noqa: E402
from predictors import callbook  # noqa: E402
from predictors import coach  # noqa: E402
from predictors import lessons  # noqa: E402
from predictors import regimes  # noqa: E402
from predictors import report_feedback  # noqa: E402
from predictors import team  # noqa: E402
from predictors.headlines import read  # noqa: E402
from predictors.chat import GroupChat  # noqa: E402
from predictors.paper_learning import ballot_guidance, broker_reviews  # noqa: E402
from predictors.openai_provider import OpenAIError, OpenAIProvider  # noqa: E402
from predictors.clayton_stats import forecast as clayton_forecast  # noqa: E402
from predictors.council import BEAR, BULL, STATS, RiskRules, Taylor, council_agents, run_council_round, settle_council_round  # noqa: E402
from predictors.ledger import Ledger  # noqa: E402
from predictors.market_data import BENCHMARK, AlpacaData, MarketDataError, _ny_date, alpaca_cases, tickers_arg  # noqa: E402
from predictors.providers import get_provider  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402
from research import cameron_x  # noqa: E402


def cameron_research(report):
    """Cameron's X report as research items: a summary item, then one item per post (dated by the post)."""
    items = [{"agent": "Cameron", "ticker": report["ticker"], "source": report["source"],
              "timestamp": report["timestamp"], "finding": report["finding"][:400],
              "uncertainty": report["uncertainty"][:450], "links": report.get("source_links", [])[:8], "lean": 0}]
    for kind, key in (("Fact", "facts"), ("Speculation", "speculation")):
        for i in report.get(key, [])[:4]:
            label = "Unconfirmed claim (small or unverified account)" if i.get("unconfirmed") else kind
            tier = {"trusted": "trusted outlet/official", "established": "large verified account, not on trusted list",
                    "unvetted": "small or unverified account"}.get(i.get("source_tier"))
            items.append({"agent": "Cameron", "ticker": report["ticker"],
                          "source": f"X post by @{i['author']}" + (f" ({tier})" if tier else ""),
                          "timestamp": i["posted_at"], "finding": f"{label}: {i['claim']}"[:300],
                          "uncertainty": cameron_x.item_uncertainty(i, kind), "links": [i["url"]],
                          # Only a sourced fact may help choose the trade's direction; guesses are for the debate.
                          "lean": (read(i["claim"], report["ticker"])["lean"]
                                   if kind == "Fact" and not i.get("unconfirmed") else 0)})
    return items


class State:
    def __init__(self, root):
        self.root = Path(root)
        for d in ("pending", "settled", "days"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.ledger = Ledger(str(self.root / "ledger.jsonl"))
        self.claude_log = self.root / "claude_spend.jsonl"
        self.grok_log = self.root / "grok_spend.jsonl"

    def pending(self):
        return sorted(self.root.glob("pending/*.json"))

    def save_pending(self, rec):
        (self.root / "pending" / f"{rec['run_id']}.json").write_text(json.dumps(rec, indent=1))

    def settle_file(self, path, result, day):
        out = self.root / "settled" / day
        out.mkdir(parents=True, exist_ok=True)
        (out / path.name).write_text(json.dumps(result, indent=1))
        path.unlink()

    def day_file(self, day):
        return self.root / "days" / f"{day}.json"

    def add_costs(self, day, costs):
        p = self.root / "costs.json"
        data = json.loads(p.read_text()) if p.exists() else {"by_day": {}}
        d = data["by_day"].setdefault(day, {})
        for agent, usd in costs.items():
            if usd:
                d[agent] = round(d.get(agent, 0.0) + usd, 6)
        p.write_text(json.dumps(data, indent=1, sort_keys=True))


def make_providers(args, state, emit):
    """Patrick on Claude (paid) or the mock; Matthew is always the free mock stand-in here."""
    provider = get_provider("mock")
    claude = None
    if args.patrick == "claude":
        claude = ClaudeProvider(effort=args.effort, allow_spend=args.allow_spend, emit=emit, max_tokens=args.max_tokens,
                                cap=SpendCap(run_limit=args.claude_limit, total_limit=args.claude_total,
                                             log_path=str(state.claude_log)))
        provider = RoutedProvider({BULL: claude}, default=provider)
    return provider, claude


def make_coach_provider(args, state, log_name, run_limit=coach.RUN_LIMIT):
    """Claude, for the final call when agents are failing (predictors/coach.py). None when he is off or unpaid."""
    if not (coach.enabled() and args.patrick == "claude" and args.allow_spend):
        return None
    return ClaudeProvider(model=coach.MODEL, effort="medium", allow_spend=True, max_tokens=coach.MAX_TOKENS,
                          cap=coach.WeekCap(state.root, log_name, run_limit=run_limit))


def paid_reviews():
    """Whether Patrick reviews finished rounds on Claude. PATRICK_REVIEWS=off scores them with the free fixed rules."""
    return os.environ.get("PATRICK_REVIEWS", "").strip().lower() not in {"0", "false", "no", "off"}


def make_review_providers(args, state, emit):
    """Settling has its own Claude budget (low effort) so reviews never eat the morning's decision budget.
    Returns (provider for rounds Patrick decided on Claude, free provider for everything else, claude or None)."""
    free = get_provider("mock")
    if args.patrick != "claude" or not paid_reviews():
        return free, free, None
    claude = ClaudeProvider(effort=args.review_effort, allow_spend=args.allow_spend, emit=emit,
                            max_tokens=min(args.max_tokens, 3000),
                            cap=SpendCap(run_limit=args.review_limit, total_limit=args.claude_total,
                                         log_path=str(state.claude_log)))
    return RoutedProvider({BULL: claude}, default=free), free, claude


def settle(state, data, provider, emit, log=print, now=None, matthew=None, free_provider=None, only=None):
    """Finish every pending round whose next session has closed. Returns the settled results.
    Rounds where Patrick did not decide on Claude (practice and test rounds) are reviewed by the free
    provider; if the review budget runs out, the rest are reviewed free too (never left unsettled).
    only(record) -> bool limits it to some rounds (the all-day watch settles its own in the evening)."""
    free_provider = free_provider or provider
    done = []
    files = state.pending()
    if only:
        files = [f for f in files if only(json.loads(f.read_text()))]
    if not files:
        log("Settle: nothing pending.")
        return done
    recs = [(f, json.loads(f.read_text())) for f in files]
    groups = {}
    for f, rec in recs:
        groups.setdefault(rec["case"]["as_of"], []).append((f, rec))
    for as_of, group in sorted(groups.items()):
        symbols = sorted({rec["case"]["ticker"] for _, rec in group} | {BENCHMARK})
        sessions = data.sessions_after(symbols, as_of, now=now)
        spy = sessions.get(BENCHMARK) or []
        for f, rec in group:
            bars = sessions.get(rec["case"]["ticker"]) or []
            if not bars:
                log(f"Settle: {rec['run_id']} still waiting for the session after {as_of} to close.")
                continue
            day, open_px, close_px = bars[0]
            outcome = {"date": day, "open_usd": round(open_px, 2), "close_usd": round(close_px, 2)}
            if rec.get("intraday"):
                # Decided during this session at its price then: filled there (the case's last price), not at the open.
                if day != rec["intraday"]["day"]:
                    log(f"Settle: {rec['run_id']} intraday day {rec['intraday']['day']} but next session is {day}; "
                        "scoring on that session's close.")
                del outcome["open_usd"]
            spy_day = next((b for b in spy if b[0] == day), None)
            if spy_day and rec.get("benchmark_close_usd"):
                outcome["benchmark_return_pct"] = round((spy_day[2] / rec["benchmark_close_usd"] - 1) * 100, 3)
            paper = state.root / "paper" / f.name
            if paper.exists():
                outcome["alpaca_paper"] = json.loads(paper.read_text(encoding="utf-8"))
            is_openai_round = (rec.get("modes") or {}).get(BEAR) == "openai"
            if is_openai_round and matthew is None:
                log(f"Settle: {rec['run_id']} needs Matthew's OpenAI configuration to review.")
                continue

            def reviewers(base):
                if matthew is None:
                    return base
                return RoutedProvider({BEAR: matthew if is_openai_round else get_provider("mock")}, default=base)

            paid = (rec.get("modes") or {}).get("Patrick") == "claude"
            try:
                result = settle_council_round(rec, outcome, reviewers(provider if paid else free_provider),
                                              state.ledger, emit)
            except (SpendCapError, ClaudeError) as e:
                log(f"Settle: Patrick's review budget is used up ({e}); reviewing the rest for free.")
                provider = free_provider
                result = settle_council_round(rec, outcome, reviewers(free_provider), state.ledger, emit)
            result["learning"] = lessons.digest(rec)
            result["outcome"]["date"] = day
            state.settle_file(f, result, day)
            o = result["outcome"]
            fill = f"open ${o['open_usd']:g}" if "open_usd" in o else f"decided at ${o['entry_usd']:g}"
            line = f"Settle: {result['ticker']} {day} {fill} close ${o['close_usd']:g} ({o['return_pct']:+.2f}%)"
            if result["trade"]:
                line += f", Taylor P&L ${o['taylor_pnl_usd']:+.2f}"
            elif result["proposal"]:
                line += f", no trade (would have made ${o['proposed_trade_pnl_usd']:+.2f})"
            log(line)
            done.append(result)
    return done


def decide(args, state, data, provider, emit, cameron_provider=None, log=print, store=None, coach_provider=None):
    """Scan, research and run today's council rounds; each is saved as pending.

    store: the lessons memory. Patrick reads his live lessons in his prompt, Clayton uses his re-tuned call
    threshold, and each round records which lessons version it ran with."""
    store = store or lessons.empty_store()
    tickers = tickers_arg(args.tickers)
    use_board = team.enabled() and not tickers and getattr(args, "board_size", 0) > args.top
    regime_note, regime = regimes.block_for_data(data, BENCHMARK, log=log)
    rules = RiskRules.from_env()
    cases = alpaca_cases(tickers, mode="live", data=data, news=True, scan=None if tickers else args.scan,
                         top=args.board_size if use_board else args.top, log=log, setups=True,
                         shorts=rules.max_shorts_per_day if rules.shorts and regime == "bear" else 0,
                         short_max_usd=rules.short_cap_usd())
    spy = dict(data.daily_closes([BENCHMARK], days=3).get(BENCHMARK) or [])
    if regime_note:
        emit({"type": "note", "agent": "Taylor", "kind": "regime", "text": regime_note[:1400]})
    if use_board:
        # Taylor leads: free teammates triage the wider list, only setups and real news go to the paid council.
        day = _ny_date(datetime.now(timezone.utc))
        chat = GroupChat(f"board-{day}", None, emit, title=f"Team board {day}")
        _, cases = team.morning_board(state.root, day, cases, args.top, emit, chat=chat,
                                      explore_slots=getattr(args, "explore_slots", team.EXPLORE_SLOTS), log=log)
        for c in cases:
            if regime:
                c["team"]["regime_line"] = f"Market regime today: {regime}."
    return run_cases(args, state, cases, provider, emit, cameron_provider, log=log, store=store,
                     benchmark=lambda case: spy.get(case["as_of"]), regime_note=regime_note, regime=regime,
                     coach_provider=coach_provider)


def run_cases(args, state, cases, provider, emit, cameron_provider=None, log=print, store=None, taylor=None,
              benchmark=lambda case: None, cost_check=None, regime_note="", regime=None,
              coach_provider=None):
    """Cameron's research, then a council round per case, each saved as pending. Used by the morning round
    and by the all-day watch (examples/intraday_watch.py). cost_check(case) may return a reason to stop
    before a case (the watch's daily cap)."""
    store = store or lessons.empty_store()
    card, card_day = report_feedback.load(state.root), _ny_date(datetime.now(timezone.utc))
    z_call = store["settings"]["Clayton"]["z_call"]
    # One Taylor for the day: the trade limit and cash carry across the picks.
    taylor = taylor or Taylor(rules=RiskRules.from_env(), weights=callbook.live_weights(card_day))
    if taylor.vote_weights or taylor.setup_weights:
        log(f"Track records in use: votes {taylor.vote_weights or 'equal'}, setups {taylor.setup_weights or 'equal'}")
    rounds, costs, stopped = [], {"Cameron": 0.0}, None
    use_team = team.enabled()
    failing, record = {}, (0, 0)
    if coach_provider:
        past = lessons.settled_results(state.root)
        failing, record = coach.struggles(past, card, card_day), coach.track_record(past)
        log("Needs help, so Claude makes the final call: " + "; ".join(f"{a} ({w})" for a, w in failing.items())
            if failing else "Nobody is failing; the team decides on its own.")
    for case in cases:
        if cost_check and (why := cost_check(case)):
            stopped = f"{case['ticker']}: not started, {why}"
            log(stopped)
            break
        when = (f"decide at ${case['prior_closes_usd'][-1]:g} ({case['intraday']['at'][11:16]} UTC)"
                if case.get("intraday") else
                f"decide before the open, last close {case['as_of']} ${case['prior_closes_usd'][-1]:g}")
        log(f"{case['ticker']}: {when}, {sum(r['agent'] == 'Dillon' for r in case['research'])} Dillon headline(s)")
        if case.get("setup") and regime and not regimes.setup_allowed(case["setup"]["name"], regime):
            log(f"  Setup {case['setup']['name']} not used: it has lost money in {regime} markets (normal vote only)")
            case["setup_skipped"] = {"name": case["setup"]["name"], "regime": regime}
            case["setup"] = None
        if case.get("setup") and taylor.setup_weights.get(case["setup"]["name"]) == 0:
            log(f"  Setup {case['setup']['name']} not used: its live record is losing money (normal vote only)")
            case["setup"] = None
        if case.get("setup"):
            log(f"  Setup: {case['setup']['why']}")
        if cameron_provider and use_team and not team.cameron_needed(case):
            log("  Cameron: not needed, Dillon has headlines on this one (researchers split the stocks)")
        elif cameron_provider:
            try:
                cam = cameron_provider(case["ticker"])
                case["research"] = cameron_research(cam) + case["research"]
                costs["Cameron"] += cam.get("cost_usd", 0.0)
                log(f"  Cameron ({cam['provider']}): {len(cam['facts'])} fact(s), {len(cam['speculation'])} "
                    f"speculation, ${cam.get('cost_usd', 0):.4f}")
            except (cameron_x.SpendCapError, cameron_x.GrokError, ValueError) as e:
                log(f"  Cameron skipped: {e}")
        try:
            bull, bear, clayton = council_agents(provider, lambda pub: clayton_forecast(pub, z_call=z_call))
            bull.lessons = report_feedback.join(regime_note, lessons.prompt_block(store, BULL),
                                                lessons.backtest_block(BULL),
                                                report_feedback.prompt_block(card, BULL, card_day))
            use_openai = getattr(args, "matthew", "mock") == "openai"
            if use_openai:
                bear.lessons = report_feedback.join(regime_note, lessons.prompt_block(store, BEAR),
                                                    report_feedback.prompt_block(card, BEAR, card_day))
            if use_team:  # full context: role, exact output, recipients, why this stock, its history here
                hist = team.stock_history(state.root, case["ticker"])
                bull.lessons = report_feedback.join(team.team_brief(case, BULL, hist), bull.lessons)
                bear.lessons = report_feedback.join(team.team_brief(case, BEAR, hist), bear.lessons)
            helper = None
            if coach_provider:
                advised = (bull, bear) if use_openai else (bull,)
                for debater in advised:
                    debater.lessons = report_feedback.join(debater.lessons,
                                                           coach.latest_advice(state.root, debater.name, card_day))
                    if debater.name in failing:
                        debater.help = coach.help_block(failing[debater.name])
                helper = coach.Coach(coach_provider, failing, record)
            if getattr(args, "paper_learning", False):
                for debater in (bull, bear):
                    debater.paper_learning = ballot_guidance(state.ledger, debater.name)
            rec = run_council_round(case, provider, state.ledger, emit, taylor=taylor, defer_outcome=True,
                                    agents=(bull, bear, clayton), debate_turns=getattr(args, "debate_turns", 0),
                                    chat_title=(f"All-day watch: {case['ticker']}" if case.get("intraday") else
                                                f"Pre-market round: {case['ticker']}"),
                                    matthew_rebuttal=use_openai,
                                    ask=(lambda pub, a, say: team.ask_teammates(pub, a, say)) if use_team else None,
                                    coach=helper)
        except (SpendCapError, ClaudeError, OpenAIError) as e:
            stopped = f"{case['ticker']}: stopped, {e}"
            log(stopped)
            break
        rec["benchmark_close_usd"] = benchmark(case)
        if regime:
            rec["regime"] = regime  # so lessons and grades can be counted per kind of market
        if case.get("intraday"):
            rec["intraday"] = case["intraday"]
        if case.get("team"):
            rec["team"] = {k: v for k, v in case["team"].items() if k != "findings"}
        if use_team:
            board = team.TeamBoard(state.root, _ny_date(datetime.now(timezone.utc)))
            run = "watch" if case.get("intraday") else "morning"
            tid = board.add("council", case["ticker"], run=run, lane=(case.get("team") or {}).get("lane", run))
            board.complete(tid, "Council", {"run_id": rec["run_id"], "voted": bool(rec["votes"]),
                                           "trade": bool(rec["trade"])})
        rec["decided_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        rec["modes"] = lessons.modes_for(getattr(args, "patrick", "mock"), getattr(args, "cameron", "mock")
                                         if cameron_provider else "off", getattr(args, "matthew", "mock"))
        rec["lessons_version"] = store.get("version", 0)
        if getattr(args, "on_demand_id", None):
            rec["manual_batch"] = args.on_demand_id
        state.save_pending(rec)
        rounds.append(rec)
        p, s = rec["proposal"], rec["stats"]
        if not p:
            log("  Taylor: no proposal.")
        elif not rec["votes"]:
            log(f"  Taylor proposed {p['side']} {p['qty']}; no vote (gate: "
                + ", ".join(f"{n} {'yes' if g['worth_voting'] else 'pass'}" for n, g in rec["gate"].items()) + ")")
        else:
            log(f"  Taylor proposed {p['side']} {p['qty']}; votes "
                + ", ".join(f"{n} {v['vote']}" for n, v in rec["votes"].items())
                + ("; TRADE OPEN (simulated)" if rec["trade"] else "; no trade"))
        log(f"  Clayton: {s['direction']} {s['expected_return_pct']:+.2f}% p={s['probability']:.2f}")
    return rounds, costs, stopped


def main(argv=None, data=None, now=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", default="data/daily", help="folder for pending/settled rounds, ledger and spend logs")
    ap.add_argument("--scan", choices=["nasdaq100", "sp500", "both"], default="both")
    ap.add_argument("--top", type=int, default=3, help="most stocks to run full (paid) rounds on (default 3)")
    ap.add_argument("--board-size", type=int, default=team.BOARD_SIZE,
                    help="candidates the free teammates triage on the team board (TEAM_MODE=off: the old top-N scan)")
    ap.add_argument("--explore-slots", type=int, default=team.EXPLORE_SLOTS,
                    help="practice councils a day on stocks with no setup and no news")
    ap.add_argument("--tickers", help="comma list instead of a scan")
    ap.add_argument("--cameron", choices=["grok", "mock", "off"], default="mock")
    ap.add_argument("--cameron-days", type=int, default=1, help="days of X posts (1-7)")
    ap.add_argument("--patrick", choices=["claude", "mock"], default="mock")
    ap.add_argument("--matthew", choices=["openai", "mock"], default="mock")
    ap.add_argument("--debate-turns", type=int, default=3, choices=range(0, 4), metavar="0-3",
                    help="debate before the vote: Matthew rebuts, Patrick answers, Matthew's final word (0 = off)")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--paper-learning", action="store_true", help="Enable exploratory paper ballots and broker reviews")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--max-tokens", type=int, default=5000)
    ap.add_argument("--grok-per-stock", type=float, default=0.15, help="USD cap on Grok per stock")
    ap.add_argument("--grok-total", type=float, default=15.0, help="USD cap on Grok across all daily runs")
    ap.add_argument("--claude-limit", type=float, default=0.50, help="USD cap on Claude per run")
    ap.add_argument("--claude-total", type=float, default=10.0, help="USD cap on Claude across all daily runs")
    ap.add_argument("--review-limit", type=float, default=0.25, help="USD cap on Patrick's Claude reviews per run")
    ap.add_argument("--review-effort", default="low", help="Claude effort for Patrick's reviews (default low)")
    ap.add_argument("--settle-only", action="store_true")
    ap.add_argument("--force", action="store_true", help="decide even if today already ran or it is the weekend")
    ap.add_argument("--on-demand-id", help="Record an extra test separately from the scheduled day")
    ap.add_argument("--feed", default="iex")
    ap.add_argument("--pace", type=float, default=1.0)
    args = ap.parse_args(argv)
    if args.on_demand_id and (not args.on_demand_id.isascii() or not args.on_demand_id.isdecimal()):
        ap.error("--on-demand-id must contain only ASCII digits")
    if args.matthew == "openai" and not args.allow_spend:
        ap.error("--matthew openai requires --allow-spend")

    now = now or datetime.now(timezone.utc)
    today = _ny_date(now)
    state = State(args.state)
    if args.on_demand_id and (state.root / "manual" / f"{args.on_demand_id}.json").exists():
        print(f"On-demand test {args.on_demand_id} already recorded.")
        return 0
    data = data or AlpacaData(feed=args.feed)
    sender = TowersSender(pace=args.pace)
    emit = sender if sender.urls else (lambda event: None)
    provider, claude = make_providers(args, state, emit)
    matthew = None
    if args.matthew == "openai":
        try:
            matthew = OpenAIProvider(log_path=str(state.root / "matthew_openai_spend.jsonl"))
            matthew.check_access()
        except OpenAIError as e:
            ap.error(str(e))
        provider = RoutedProvider({BEAR: matthew}, default=provider)
    review_provider, free_provider, review_claude = make_review_providers(args, state, emit)
    summary = {"day": today, "ran_at": now.replace(microsecond=0).isoformat(), "settled": [], "decided": []}
    code = 0

    # 1. Settle yesterday's (or older) rounds.
    try:
        settled = [] if args.on_demand_id else settle(state, data, review_provider, emit, now=now, matthew=matthew,
                                                      free_provider=free_provider)
    except (SpendCapError, ClaudeError, OpenAIError) as e:
        print(f"Settle stopped: {e}")
        settled, code = [], 1
    except MarketDataError as e:
        print(f"Alpaca: {e}")
        return 1
    if args.paper_learning and not args.on_demand_id and matthew and review_claude and args.cameron == "grok":
        def post_trade_cameron(ticker, summary):
            cap = cameron_x.SpendCap(run_limit=args.grok_per_stock, total_limit=args.grok_total,
                                     reserve=min(0.08, args.grok_per_stock), log_path=str(state.grok_log))
            source = cameron_x.get_x_provider("grok", allow_spend=args.allow_spend, cap=cap)
            exit_time = summary.get("exit_at")
            until = None
            if exit_time:
                day_after = datetime.fromisoformat(exit_time).astimezone(timezone.utc).date() + timedelta(days=1)
                if day_after <= now.astimezone(timezone.utc).date():
                    until = day_after.isoformat()
            found = source.report(ticker, days=min(14, max(3, summary.get("hold_days", 1) + 2)),
                                  until=until, post_trade=summary)
            items = [{"claim": item["claim"][:350], "url": item["url"],
                      "posted_at": item.get("posted_at"), "source_tier": item.get("source_tier"),
                      "kind": kind}
                     for kind in ("facts", "speculation") for item in found.get(kind, [])[:3]
                     if item.get("url") and item.get("claim")]
            return {"items": items, "uncertainty": found.get("uncertainty"), "cost_usd": found.get("cost_usd", 0)}

        try:
            broker_reviews(state, post_trade_cameron, RoutedProvider({BEAR: matthew}, default=review_provider),
                           matthew, emit, print)
        except (SpendCapError, ClaudeError, OpenAIError, cameron_x.SpendCapError, cameron_x.GrokError) as e:
            print(f"Broker feedback deferred: {e}")
    if team.enabled():
        try:
            team.score_boards(state.root, data, today, emit)
        except (MarketDataError, OSError, ValueError, KeyError) as e:
            print(f"Board scorecard skipped: {e}")
    # 1b. Learn from everything settled so far (free): update the lessons memory and show it on the towers.
    store, changes = lessons.update(state.root, today)
    for note in lessons.towers_notes(store, changes):
        emit(note)
    if lessons.backtest_note():
        emit(lessons.backtest_note())
    card = report_feedback.load(state.root)
    for note in report_feedback.towers_notes(card, today):
        emit(note)
    if card and report_feedback.fresh(card, today):
        summary["report_card"] = {a: c.get("grade") for a, c in card["agents"].items()}
    summary["lessons"] = lessons.summary(store, changes)
    for c in changes:
        print(f"Lessons v{store['version']}: {c['change']} {c['lesson']} ({c['why']})")

    summary["settled"] = [{"ticker": r["ticker"], "run_id": r["run_id"], "trade": bool(r["trade"]),
                           "outcome": r["outcome"], "scores": r["scores"]} for r in settled]

    # 2. Decide today's rounds (weekdays only, once a day).
    weekday = datetime.fromisoformat(today).weekday() < 5
    costs = {"Cameron": 0.0}
    if args.settle_only or (not weekday and not args.force):
        print("Decide: skipped (" + ("settle only" if args.settle_only else "weekend") + ").")
    elif (state.day_file(today).exists() and json.loads(state.day_file(today).read_text()).get("decided")
          and not (args.force or args.on_demand_id)):
        print(f"Decide: already ran today ({today}); use --force to run again.")
    else:
        cam = None
        if args.cameron != "off":
            def cam(ticker):
                kw = {}
                if args.cameron == "grok":
                    kw = {"allow_spend": args.allow_spend,
                          "cap": cameron_x.SpendCap(run_limit=args.grok_per_stock, total_limit=args.grok_total,
                                                    reserve=min(0.08, args.grok_per_stock), log_path=str(state.grok_log))}
                xp = cameron_x.get_x_provider(args.cameron, **kw)
                xp.lessons = report_feedback.join(lessons.prompt_block(store, "Cameron"),
                                                  report_feedback.prompt_block(card, "Cameron", today))
                return xp.report(ticker, days=max(1, min(7, args.cameron_days)))
        try:
            coach_provider = make_coach_provider(args, state, state.claude_log.name)
            rounds, costs, stopped = decide(args, state, data, provider, emit, cam, store=store,
                                            coach_provider=coach_provider)
            if coach_provider:
                costs["Claude"] = coach_provider.cap.run_spent
        except MarketDataError as e:
            print(f"Alpaca: {e}")
            return 1
        if stopped:
            code = 1
        summary["decided"] = [{"ticker": r["case"]["ticker"], "run_id": r["run_id"], "as_of": r["case"]["as_of"],
                               "proposal": r["proposal"], "gate": r["gate"], "votes": r["votes"],
                               "trade_open": bool(r["trade"]),
                               "clayton": {k: r["stats"][k] for k in ("direction", "expected_return_pct", "probability")}}
                              for r in rounds]
        summary["stopped"] = stopped

    costs["Patrick"] = (claude.cap.run_spent if claude else 0.0) + (review_claude.cap.run_spent if review_claude else 0.0)
    state.add_costs(today, costs)
    summary["costs_usd"] = {"Cameron": round(costs["Cameron"], 4), "Patrick": round(costs["Patrick"], 4),
                            "Claude_final_calls": round(costs.get("Claude", 0.0), 4),
                            "Patrick_reviews_part": round(review_claude.cap.run_spent if review_claude else 0.0, 4)}
    if claude:
        summary["claude_total_spent_usd"] = round(claude.cap.total_spent(), 4)
    if matthew:
        summary["matthew_openai"] = {"completed_calls": matthew.completed_calls,
                                     "reserved_usd": round(matthew.cap.run_spent, 6),
                                     "total_reserved_usd": round(matthew.cap.total_spent(), 6)}
    report_path = state.day_file(today)
    if args.on_demand_id:
        report_path = state.root / "manual" / f"{args.on_demand_id}.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
    prev = json.loads(report_path.read_text()) if report_path.exists() else {}
    if prev and not summary["decided"]:
        summary["decided"] = prev.get("decided", [])
    if args.paper_learning:
        summary["paper_learning"] = {}
        for name in (BULL, BEAR):
            ballots = [r["votes"][name]["vote"] for r in summary["decided"] if name in r.get("votes", {})]
            scores = [r["scores"][name]["vote_correct"] for r in settled
                      if name in r.get("votes", {}) and name in r.get("scores", {})]
            summary["paper_learning"][name] = {
                "opportunities": sum(bool(r["proposal"]) for r in summary["decided"]),
                "ballots": len(ballots), "backed": ballots.count("yes"),
                "settled_ballots": len(scores), "correct": sum(scores),
            }
    report_path.write_text(json.dumps(summary, indent=1))
    state.ledger.verify()
    print(f"\nSpend today: Cameron ${costs['Cameron']:.4f}, Patrick ${costs['Patrick']:.4f}, "
          f"Claude's final calls ${costs.get('Claude', 0.0):.4f}. "
          f"Pending rounds: {len(state.pending())}.")
    if sender.urls:
        print(f"Towers: {sender.accepted} of {sender.sent} events accepted")
        for e in sorted(set(sender.errors)):
            print(f"  {e}")
        if sender.errors:
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
