"""Run the call book: settle old calls, write down new ones, update the weights. No orders anywhere.

    python3 examples/call_book.py --store runs/book                                   # free: mock models
    python3 examples/call_book.py --store runs/book --claude --allow-spend            # paid, capped

New calls each run (whichever apply):
  Patrick:sheet      about 30 stocks a day, rated in one call after the close (paid)
  Quinn:earnings     each new earnings report, read next to last quarter's (paid)
  Quinn:report       each new 10-Q / 10-K, read against the last one (paid)
  Quinn:small        the same for companies worth $150M-$2B, held 20 sessions against the Russell 2000 (paid;
                     its own record and its own --small-week-cap, predictors/smallcaps.py)
  Clayton:sheet      every stock where his statistics lean one way (free)
  Dillon:headlines   every stock whose headlines since the last close lean one way (free)
  Dillon:reading     the same headlines, read by predictors/headlines.py (free)
  Setups:<name>      every gap-and-go and breakout, over its tested 10-day hold (free)
  Patrick/Matthew:council   their votes in the morning rounds, scored open to close (read from the records)

Budget: --run-cap a run, --week-cap a week for this work, and never past --team-cap for all of Nate's agents together
in a Monday-Sunday week. The team's other spend is read from their own logs (--spend-log), and what they may still
spend this week is set aside first.
"""
import argparse
import glob
import itertools
import json
import math
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors import callbook as cb  # noqa: E402
from predictors import filings, lessons, smallcaps  # noqa: E402
from predictors.agents import AgentError  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.clayton_stats import analyze  # noqa: E402
from predictors.dillon_news import reports_from_articles  # noqa: E402
from predictors.filing_reader import SMALL, Quinn, SheetPatrick  # noqa: E402
from predictors.market_data import (BENCHMARK, AlpacaData, MarketDataError, _ny_date, _ny_offset,  # noqa: E402
                                    close_time_utc, universe)
from predictors.providers import ModelProvider, _sentiment  # noqa: E402
from predictors.setups import detect  # noqa: E402
from predictors.towers import TowersSender  # noqa: E402

LEAN = 0.06                 # the free rules only say "up" or "down"; written down as 56% / 44%
OTHERS_PER_DAY = 2.20       # most the other agents usually spend on a trading day (all-day cap 2.00 + training reps)
SMALL_READER = "QuinnSmall"  # the name on his small-company calls in the spend log
FILING_AGE_DAYS = 3         # older filings are skipped, never read late


class MockProvider(ModelProvider):
    """Free stand-in for test runs: no opinion on anything."""
    name = "mock"

    def generate(self, request):
        if request.task == "read_filing":
            return json.dumps({"what_changed": ["test"], "guidance": "none given", "tone": "same", "p_beat": 0.5, "side": "beat",
                               "already_priced": "test", "against": "test", "summary": "Mock reading."})
        rows = [json.loads(x) for x in request.prompt.split("\n") if x.startswith('{"ticker"')]
        k = max(1, len(rows) // 4)
        return json.dumps({"calls": [{"ticker": r["ticker"], "p_beat": 0.5, "why": "mock",
                                      "side": "best" if i < k else "worst" if i < 2 * k else "middle"}
                                     for i, r in enumerate(rows)]})


# ------------------------------------------------------------------ budget

def week_spend(paths, today, agent=None):
    """USD logged since Monday (New York) in the given jsonl spend logs."""
    day = datetime.fromisoformat(today)
    monday = (day - timedelta(days=day.weekday())).strftime("%Y-%m-%d")
    total = 0.0
    for p in paths:
        for row in cb.read_jsonl(p):
            at = datetime.fromisoformat(row["at"].replace("Z", "+00:00"))
            if monday <= _ny_date(at) <= today and agent in (None, row.get("agent")):
                total += float(row.get("cost_usd") or 0)
    return total


def allowance(run_cap, week_cap, team_cap, own, others, now):
    """USD this run may spend. Money the other agents may still need this week is set aside first."""
    ny = now + _ny_offset(now)
    days_left = max(0, 5 - ny.weekday()) - (1 if ny.weekday() < 5 and ny.hour >= 16 else 0)
    return max(0.0, min(run_cap, week_cap - own, team_cap - own - others - OTHERS_PER_DAY * days_left))


# ------------------------------------------------------------------ the calls

def market_open(now):
    ny = now + _ny_offset(now)
    return ny.weekday() < 5 and (9, 25) <= (ny.hour, ny.minute) < (16, 15)


def pct(a, b):
    return round((b / a - 1) * 100, 2)


def numbers(bars):
    c, v = [b[4] for b in bars], [b[5] for b in bars]
    r = [math.log(y / x) for x, y in zip(c[-61:], c[-60:])]
    m = sum(r) / len(r)
    avg_v = sum(v[-21:-1]) / 20
    return {"close": round(c[-1], 2), "d1": pct(c[-2], c[-1]), "d5": pct(c[-6], c[-1]), "d20": pct(c[-21], c[-1]),
            "d60": pct(c[-61], c[-1]), "d250": pct(c[-251], c[-1]) if len(c) > 250 else None,
            "vol": round(math.sqrt(sum((x - m) ** 2 for x in r) / len(r)) * 100, 2),
            "from_high": pct(max(c[-252:]), c[-1]), "volume_x": round(v[-1] / avg_v, 2) if avg_v else None}


def free_calls(bars, news, now, z_call=None):
    """Clayton, Dillon and the chart setups on every stock."""
    out, setups = [], {}
    spy = [b[4] for b in bars[BENCHMARK]]
    for t, b in bars.items():
        if t == BENCHMARK:
            continue
        try:
            s = analyze([x[4] for x in b], spy[-6:], z_call)
            if s["call"]:   # his own rule for when the numbers are strong enough to say something
                out.append(cb.make_call("Clayton", "sheet", t, 0.5 + math.copysign(LEAN, s["z"]), now, why=f"z {s['z']:+.3f}"))
        except (ValueError, ZeroDivisionError, KeyError):
            pass
        if s := detect(b):
            setups[t] = s
            out.append(cb.make_call("Setups", s["name"], t, 0.5 + LEAN, now, horizon=s["hold_days"], why=s["why"]))
        # Two readings of the same headlines, scored side by side: the old word list, and the reader the council
        # uses since 2026-12-22 (predictors/headlines.py). Only new days can say which one is worth more.
        lean = sum(r["lean"] for r in news.get(t, []))
        if lean:
            out.append(cb.make_call("Dillon", "reading", t, 0.5 + math.copysign(LEAN, lean), now,
                                    why=f"{lean:+d} over {len(news[t])} headline(s)"))
        lean = sum(_sentiment(r["finding"]) for r in news.get(t, []))
        if lean:
            out.append(cb.make_call("Dillon", "headlines", t, 0.5 + math.copysign(LEAN, lean), now,
                                    why=f"{lean:+d} over {len(news[t])} headline(s)"))
    return out, setups


def pick_sheet(bars, news, setups, running, size, seed):
    """Half the sheet is where something happened (setups, then most headlines), the rest is drawn at random so the
    record says how he does on ordinary stocks too. Stocks he still has a call running on wait their turn."""
    free = sorted(t for t in bars if t != BENCHMARK and t not in running)
    eventful = sorted((t for t in free if t in setups or news.get(t)), key=lambda t: (t not in setups, -len(news.get(t, [])), t))
    first = eventful[:size // 2]
    rest = [t for t in free if t not in first]
    return first + random.Random(seed).sample(rest, min(size - len(first), len(rest)))


def council_calls(root):
    """Patrick's and Matthew's votes in settled morning rounds, as calls on the session they voted on. Rounds with a
    mock voter don't count, nor do all-day rounds (they start mid-session, so the open is the wrong entry)."""
    out = []
    for f in sorted(Path(root).glob("settled/*/*.json")):
        try:
            r = json.loads(f.read_text())
        except ValueError:
            continue
        modes = (r.get("learning") or {}).get("modes") or {}
        if "-intraday-" in f.name or not r.get("proposal") or not r["outcome"].get("open_usd"):
            continue
        for agent, real in (("Patrick", "claude"), ("Matthew", "openai")):
            vote = (r.get("votes") or {}).get(agent)
            if not vote or modes.get(agent) != real:
                continue
            up = (vote["vote"] == "yes") == (r["proposal"]["side"] == "BUY")
            out.append({"id": f"{agent}:council:{r['run_id']}", "track": f"{agent}:council", "agent": agent,
                        "kind": "council", "symbol": r["ticker"], "p_beat": 0.5 + (LEAN if up else -LEAN), "horizon": 1,
                        "made_at": r["run_id"].rsplit("-", 1)[-1], "entry_day": r["outcome"]["date"],
                        "entry_inclusive": True, "why": f"voted {vote['vote']} on {r['proposal']['side']}"})
    return out


def read_filings(args, edgar, reader, bars, seen, now, emit, log):
    """Quinn's calls on new filings, biggest companies first, earnings before 10-Q/10-K."""
    since = (now - timedelta(days=FILING_AGE_DAYS)).strftime("%Y-%m-%d")
    found = filings.new_filings(edgar, [t for t in bars if t != BENCHMARK], since, seen, log)
    size = {t: sum(x[4] * x[5] for x in b[-20:]) for t, b in bars.items()}
    found.sort(key=lambda x: (x[1]["kind"] != "earnings", -size[x[0]]))
    calls = []
    for t, f, prior in found:
        if len(calls) >= args.max_filings:
            log(f"Quinn: stopped at {args.max_filings} filings this run")
            break
        try:
            docs = {**filings.compare(edgar, f, prior), "old_filed": prior["filed"] if prior else None}
            n = numbers(bars[t])
            prices = (f"close ${n['close']:g} on {bars[t][-1][0]}; {n['d1']:+.1f}% that day, {n['d5']:+.1f}% over 5 days, "
                      f"{n['d20']:+.1f}% over 20, {n['d60']:+.1f}% over 60 (S&P 500 {numbers(bars[BENCHMARK])['d5']:+.1f}% "
                      f"over 5); moves about {n['vol']:.1f}% a day. Filing accepted {f['accepted']}.")
            r = reader.read(t, f, docs, prices)
        except filings.FilingError as e:
            log(f"Quinn: {t} {f['form']} skipped, {e}")
            seen.append(f["acc"])
            continue
        except AgentError as e:
            log(f"Quinn: {t} {f['form']} no valid reading, {e}")
            seen.append(f["acc"])
            continue
        except (SpendCapError, ClaudeError) as e:
            log(f"Quinn stopped at {t}: {e}")
            break
        seen.append(f["acc"])
        calls.append(quinn_call(t, f, prior, docs, r, datetime.now(timezone.utc) if args.now is None else now, f["kind"]))
        log(f"Quinn: {t} {f['form']} ({f['kind']}) p={r['p_beat']:.2f} ({r['side']}), guidance {r['guidance']}, tone {r['tone']}: {r['summary']}")
        emit({"type": "research", "agent": "Quinn", "id": f"quinn-{f['acc']}", "source": f"SEC {f['form']}",
              "symbols": [t], "links": [filings.link(f)],
              "summary": f"{r['summary']} Odds it beats the S&P 500 over {cb.HORIZON} sessions: {r['p_beat']:.0%}. "
                         f"Changed: {' '.join(r['what_changed'])}"[:890], "uncertainty": r["against"][:390]})
    return calls


def quinn_call(t, f, prior, docs, r, now, kind, **extra):
    return cb.make_call("Quinn", kind, t, r["p_beat"], now, why=r["summary"], form=f["form"], filed=f["filed"],
                        link=filings.link(f), compared_with=prior["filed"] if prior else None, reused=docs["reused"],
                        guidance=r["guidance"], tone=r["tone"], what_changed=r["what_changed"], against=r["against"],
                        lean=1 if r["side"] == "beat" else -1, **extra)


def try_compare(edgar, filing, prior):
    try:
        return filings.compare(edgar, filing, prior)
    except filings.FilingError:
        return None


def small_queue(edgar, ok, bars, since, seen, seed, limit, until="9999", each=None):
    """([((ticker, cik, filing, prior), docs or None)] in reading order, unread earnings reports, unread 10-Q/10-K).
    `until` hides later filings (the November test looks back); `each` runs the comparisons, e.g. in parallel."""
    earnings, reports = [], []
    for c, t in sorted(ok.items(), key=lambda x: x[1]):
        try:
            fs = edgar.filings(c)
        except (filings.FilingError, KeyError, ValueError):
            continue
        for i, f in enumerate(fs):
            if f["filed"] < since or f["sic"] == smallcaps.BLANK_CHECK:
                break
            if f["acc"] not in seen and f["filed"] <= until:
                prior = next((p for p in fs[i + 1:] if p["form"] == f["form"] and p["filed"] < f["filed"]), None)
                if prior:   # without an earlier one there is nothing to compare
                    (earnings if f["kind"] == "earnings" else reports).append((t, c, f, prior))
    random.Random(seed).shuffle(reports)
    some = reports[:limit]   # downloading both versions is free but slow, so busy days are sampled
    ranked = []
    for item, docs in zip(some, each(some) if each else (try_compare(edgar, x[2], x[3]) for x in some)):
        if docs is None:
            seen.append(item[2]["acc"])
        else:
            ranked.append((docs["reused"] if docs["reused"] is not None else 1.0, item, docs))
    ranked = [(i, d) for _, i, d in sorted(ranked, key=lambda x: (x[0], x[1][0]))]
    cheap = [(i, None) for i in sorted(earnings, key=lambda x: smallcaps.dollars(bars[x[0]]))]
    return [x for pair in itertools.zip_longest(ranked, cheap) for x in pair if x], len(earnings), len(reports)


def small_prices(b, count, n_iwm, f):
    n, cap = numbers(b), b[-1][4] * count
    return cap, (f"close ${n['close']:g} on {b[-1][0]}, company worth about ${cap / 1e6:,.0f} million; {n['d1']:+.1f}% that "
                 f"day, {n['d5']:+.1f}% over 5 days, {n['d20']:+.1f}% over 20, {n['d60']:+.1f}% over 60 (Russell 2000 "
                 f"{n_iwm['d5']:+.1f}% over 5, {n_iwm['d20']:+.1f}% over 20); moves about {n['vol']:.1f}% a day. "
                 f"Filing accepted {f['accepted']}.")


def read_small(args, data, edgar, reader, iwm, seen, now, emit, log, running=()):
    """Quinn on smaller companies. What gets read is a fixed free rule, because most can't be: in turn, the 10-Q or
    10-K with the most new wording, then the earnings release of the least-traded company. One call per company at a
    time: a release and its 10-Q say much the same, and a second call would only repeat the first."""
    today = _ny_date(now)
    forms, days = smallcaps.recent_filers(edgar, today)
    if not forms:
        log("Small companies: no SEC index for the last days.")
        return []
    names, count = smallcaps.listed(edgar), smallcaps.shares(edgar, today)
    ciks = {c: names[c] for c in forms if c in names and c in count}
    bars = data.daily_bars(sorted(ciks.values()), days=260, now=now, feed=args.feed) if ciks else {}
    latest = iwm[-1][0]
    ok = {c: t for c, t in ciks.items() if (b := bars.get(t)) and b[-1][0] == latest and not smallcaps.why_not(b, count[c])}
    queue, n_earn, n_rep = small_queue(edgar, ok, bars, min(days), seen, today, args.small_compare)
    log(f"Small companies: {len(forms)} filers {min(days)} to {max(days)}, {len(ok)} qualify; "
        f"{n_earn} earnings report(s) and {n_rep} 10-Q/10-K unread")
    calls, n_iwm, running = [], numbers(iwm), set(running)
    for (t, c, f, prior), docs in queue:
        if len(calls) >= args.max_small:
            break
        if t in running:
            seen.append(f["acc"])
            continue
        try:
            docs = {**(docs or filings.compare(edgar, f, prior)), "old_filed": prior["filed"]}
            cap, prices = small_prices(bars[t], count[c], n_iwm, f)
            r = reader.read(t, f, docs, prices, horizon=smallcaps.HORIZON, against="the Russell 2000", note=SMALL)
        except (filings.FilingError, AgentError) as e:
            log(f"Quinn small: {t} {f['form']} skipped, {e}")
            seen.append(f["acc"])
            continue
        except (SpendCapError, ClaudeError) as e:
            log(f"Quinn small stopped at {t}: {e}")
            break
        seen.append(f["acc"])
        running.add(t)
        made = datetime.now(timezone.utc) if args.now is None else now
        calls.append(quinn_call(t, f, prior, docs, r, made, "small", horizon=smallcaps.HORIZON, bench=smallcaps.INDEX,
                                cost_pct=smallcaps.cost(bars[t]), cap_usd=round(cap)))
        log(f"Quinn small: {t} {f['form']} (${cap / 1e6:,.0f}M, {docs['reused'] if docs['reused'] is not None else '-'} reused) "
            f"p={r['p_beat']:.2f} ({r['side']}): {r['summary']}")
        emit({"type": "research", "agent": "Quinn", "id": f"quinn-{f['acc']}", "source": f"SEC {f['form']}, small company",
              "symbols": [t], "links": [filings.link(f)],
              "summary": f"{r['summary']} Odds it beats the Russell 2000 over {smallcaps.HORIZON} sessions: {r['p_beat']:.0%}. "
                         f"Changed: {' '.join(r['what_changed'])}"[:890], "uncertainty": r["against"][:390]})
    return calls


# ------------------------------------------------------------------ one run

def run(args, data, edgar, provider, emit, now, log=print):
    book = cb.Book(args.store)
    state_file = book.root / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {"seen": [], "sheet_for": None}

    symbols = sorted(set(universe("both")) | {BENCHMARK, smallcaps.INDEX} | {c["symbol"] for c in book.open_calls()})
    raw = data.daily_bars(symbols, days=260, now=now, feed=args.feed)
    if len(raw.get(BENCHMARK) or []) < 65:
        raise MarketDataError("no S&P 500 (SPY) prices")
    if args.rounds:
        added = book.add(council_calls(args.rounds))
        log(f"Council votes added: {len(added)}")
    done = book.settle(raw)
    log(f"Settled {len(done)} call(s) ({sum('void' in c for c in done)} without a price); {len(book.open_calls())} running")

    latest = raw[BENCHMARK][-1][0]
    main_list = set(universe("both")) | {BENCHMARK}   # raw also holds the small companies with a running call
    bars = {t: b for t, b in raw.items() if t in main_list and len(b) >= 65 and b[-1][0] == latest and all(x[4] > 0 for x in b)}
    new = []
    if market_open(now):
        log("Market is open: no daily sheet until the close.")
    elif state["sheet_for"] == latest:
        log(f"The sheet for {latest} is already done.")
    else:
        names = [t for t in bars if t != BENCHMARK]
        articles = data.news(names, close_time_utc(raw[BENCHMARK][-2][0]), now, max_pages=40)
        news = {t: r for t in names if (r := reports_from_articles(articles, t, everything=True))}
        z_call = lessons.load(Path(args.rounds))["settings"]["Clayton"]["z_call"] if args.rounds else None
        free, setups = free_calls(bars, news, now, z_call)
        new += book.add(free)
        running = {c["symbol"] for c in book.open_calls() if c["track"] == "Patrick:sheet"}
        sheet = pick_sheet(bars, news, setups, running, args.sheet, latest)
        rows = [{"ticker": t, **numbers(bars[t]), "headlines": [r["finding"][:160] for r in news.get(t, [])[:2]]} for t in sheet]
        try:
            rated = SheetPatrick(provider).rate(rows)
            new += book.add([cb.make_call("Patrick", "sheet", t, c["p_beat"], now, why=c["why"],
                                          lean={"best": 1, "worst": -1}.get(c["side"], 0)) for t, c in rated.items()])
            state["sheet_for"] = latest
            top = sorted(rated.items(), key=lambda x: -x[1]["p_beat"])
            text = (f"Practice sheet, no trades: rated {len(rated)} stocks for the next {cb.HORIZON} sessions. Most likely to "
                    f"beat the S&P 500: " + ", ".join(f"{t} {c['p_beat']:.0%}" for t, c in top[:3]) + ". Least likely: "
                    + ", ".join(f"{t} {c['p_beat']:.0%}" for t, c in top[-3:]) + ".")
            log(f"Patrick: {text}")
            emit({"type": "note", "agent": "Patrick", "kind": "sheet", "text": text})
        except (SpendCapError, ClaudeError, AgentError) as e:
            log(f"Patrick's sheet skipped: {e}")

    try:
        new += book.add(read_filings(args, edgar, Quinn(provider), bars, state["seen"], now, emit, log))
    except filings.FilingError as e:
        log(f"Filings skipped: {e}")
    if args.max_small:
        try:
            new += book.add(read_small(args, data, edgar, Quinn(provider, SMALL_READER), raw[smallcaps.INDEX], state["seen"],
                                       now, emit, log, {c["symbol"] for c in book.open_calls() if c["track"] == "Quinn:small"}))
        except (filings.FilingError, MarketDataError) as e:
            log(f"Small companies skipped: {e}")
    state["seen"] = state["seen"][-6000:]
    state_file.write_text(json.dumps(state))

    graded = cb.grades(book.settled())
    w = cb.weights(graded, now)
    (book.root / "weights.json").write_text(json.dumps(w, indent=1))
    spent = sum(r["cost_usd"] for r in cb.read_jsonl(book.root / "spend.jsonl"))
    (book.root / "report.md").write_text(cb.report(graded, book.open_calls(), spent))
    changed = {t: v["weight"] for t, v in w["tracks"].items() if v["weight"] != 1}
    if changed:
        emit({"type": "note", "agent": "Taylor", "kind": "weights",
              "text": "Track records now count: " + ", ".join(f"{t} x{x:g}" for t, x in changed.items())})
    counts = {}
    for c in new:
        counts[c["track"]] = counts.get(c["track"], 0) + 1
    log("New calls: " + (", ".join(f"{t} {n}" for t, n in sorted(counts.items())) or "none"))
    return new


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default="runs/book")
    ap.add_argument("--rounds", help="the daily-rounds records, for the council votes")
    ap.add_argument("--spend-log", action="append", default=[], help="glob of another agent's spend log (repeatable)")
    ap.add_argument("--claude", action="store_true", help="real models (paid); otherwise a free stand-in")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--patrick-model", default=None, help="default: the model Patrick uses in the live rounds")
    ap.add_argument("--quinn-model", default="claude-opus-5-6")
    ap.add_argument("--run-cap", type=float, default=0.90)
    ap.add_argument("--week-cap", type=float, default=3.50)
    ap.add_argument("--team-cap", type=float, default=15.00)
    ap.add_argument("--small-week-cap", type=float, default=2.00, help="Quinn's small-company part of --week-cap")
    ap.add_argument("--max-small", type=int, default=6, help="small companies read per run (0 = off)")
    ap.add_argument("--small-compare", type=int, default=40, help="10-Q/10-K pairs compared for new wording per run")
    ap.add_argument("--sheet", type=int, default=30)
    ap.add_argument("--max-filings", type=int, default=8)
    ap.add_argument("--feed", default="sip")
    args = ap.parse_args(argv)
    args.now = None
    now = datetime.now(timezone.utc)
    provider = MockProvider()
    if args.claude:
        log_path = Path(args.store) / "spend.jsonl"
        own = week_spend([log_path], _ny_date(now))
        paths = [p for g in args.spend_log for p in glob.glob(g)]
        if args.spend_log and len(paths) < len(args.spend_log):
            print("A spend log is missing, so the weekly budget can't be checked. Nothing paid will run.")
            left = 0.0
        else:
            others = week_spend(paths, _ny_date(now))
            left = allowance(args.run_cap, args.week_cap, args.team_cap, own, others, now)
            print(f"Budget: ${own:.2f} spent here and ${others:.2f} by the other agents this week; up to ${left:.2f} this run.")
        # The small-company share can't be used up by the big companies in earnings season, or the other way round.
        small = week_spend([log_path], _ny_date(now), agent=SMALL_READER)
        rest = max(0.0, min(left, args.week_cap - args.small_week_cap - (own - small)))
        small_left = max(0.0, min(left, args.small_week_cap - small))
        print(f"Of that, up to ${small_left:.2f} for small companies.")
        cap = SpendCap(run_limit=rest, total_limit=math.inf, log_path=str(log_path))
        small_cap = SharedCap(cap, left, run_limit=small_left, total_limit=math.inf, log_path=str(log_path))
        provider = PerAgent(
            Patrick=ClaudeProvider(model=args.patrick_model, effort="medium", cap=cap, allow_spend=args.allow_spend, max_tokens=12000),
            Quinn=ClaudeProvider(model=args.quinn_model, effort="medium", cap=cap, allow_spend=args.allow_spend, max_tokens=8000),
            QuinnSmall=ClaudeProvider(model=args.quinn_model, effort="medium", cap=small_cap, allow_spend=args.allow_spend,
                                      max_tokens=8000))
    sender = TowersSender(pace=0.5)
    try:
        run(args, AlpacaData(), filings.Edgar(), provider, sender if sender.urls else (lambda e: None), now)
    except MarketDataError as e:
        print(f"Alpaca: {e}")
        return 1
    if sender.errors:
        print("Towers: " + "; ".join(sender.errors[:3]))
    return 0


class SharedCap(SpendCap):
    """A second cap inside one run: its own limit, and together with `other` never past `together`."""

    def __init__(self, other, together, **kw):
        super().__init__(**kw)
        self.other, self.together = other, together

    def check(self, reserve):
        super().check(reserve)
        if self.run_spent + self.other.run_spent + reserve > self.together:
            raise SpendCapError(f"run limit ${self.together:.2f} reached")


class PerAgent(ModelProvider):
    def __init__(self, **by_agent):
        self.by_agent = by_agent

    def generate(self, request):
        return self.by_agent[request.agent].generate(request)


if __name__ == "__main__":
    sys.exit(main())
