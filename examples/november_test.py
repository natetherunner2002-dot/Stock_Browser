"""One look back: would Quinn's small-company calls on November 2026 filings have worked? No orders.

Quinn's model (claude-opus-5-6) has a training data cutoff of October 2026, so it can't know how these stocks did:
https://platform.claude.com/docs/en/models/opus-5-6/overview. Every rule below was fixed on 2026-12-21, before any
reading or result, and each stage is saved before the next one starts.

    select   free   sample.json    for each morning Nov 3 to Nov 23, the live rule (call_book.small_queue) picks PER_DAY
                                   filings made Nov 2 to Nov 20 using only what was known that morning
    read     paid   calls.jsonl    Quinn, with the live prompt, in random order so that a budget stop leaves a fair sample
    grade    free   report.md      20 sessions from that morning's open, against the Russell 2000, after costs

How it is judged (one stretch of market, and the 20-session windows nearly all overlap):
    main number   average edge a call after costs, as in the live record
    luck check    the calls' sides shuffled among the same stocks within the same week, 20,000 times: how often does a
                  random reader do as well? Moves shared by all small stocks can't pass for skill here.
    range         90% of resamples of whole entry days
    promising     edge after costs above zero, and under 10% of random readers do as well
    bad sign      edge below zero even before costs
    unclear       anything else
A stock's 20-session move against the index is about 15% either way, so 100 calls can only show an edge of around 3% a
call or more. A smaller real edge would come out as unclear.

Known limits: companies delisted or bought since November are missing from the SEC's current ticker list, and share
counts are the ones reported before October (so nothing in them is newer than the filing).
"""
import argparse
import json
import math
import random
import statistics as st
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples import call_book as live  # noqa: E402
from predictors import callbook as cb  # noqa: E402
from predictors import filings, smallcaps  # noqa: E402
from predictors.agents import AgentError, PredictionAgent  # noqa: E402
from predictors.claude_provider import ClaudeError, ClaudeProvider, SpendCap, SpendCapError  # noqa: E402
from predictors.filing_reader import QUINN, SMALL, Quinn  # noqa: E402
from predictors.market_data import BENCHMARK, AlpacaData  # noqa: E402

FIRST, LAST = "2026-11-02", "2026-11-20"   # filing dates
SHARES_AS_OF = "2026-09-30"
PER_DAY, READS, COMPARE = 7, 100, 40
BUDGET = 10.00
AGENT = "QuinnNovember"
SEED = "november-2026"


def as_known(adj, raw, day):
    """Daily bars up to and including `day`, at the prices people saw then: later splits and dividends undone."""
    b = [x for x in adj if x[0] <= day]
    r = {x[0]: x for x in raw}.get(day)
    if not b or b[-1][0] != day or not r or not b[-1][4] or not b[-1][5]:
        return []
    p, v = r[4] / b[-1][4], r[5] / b[-1][5]
    return [(x[0], x[1] * p, x[2] * p, x[3] * p, x[4] * p, x[5] * v) for x in b]


def compare_one(item):
    return live.try_compare(filings.Edgar(pause=0.55), item[2], item[3])


def pick(edgar, sessions, day_filers, names, count, adj, raw, each=None, per_day=PER_DAY, log=print):
    """The sample, morning by morning. sessions: trading days, oldest first."""
    sample, seen, taken = [], [], set()
    for prev, morning in zip(sessions, sessions[1:]):
        if not FIRST <= prev <= LAST:
            continue
        since = max(FIRST, (datetime.fromisoformat(morning) - timedelta(days=3)).strftime("%Y-%m-%d"))
        ciks = {c for d, f in day_filers.items() if since <= d < morning for c in f}
        bars, ok = {}, {}
        for c in sorted(ciks):
            t = names.get(c)
            if t and c in count and t not in taken:
                b = as_known(adj.get(t) or [], raw.get(t) or [], prev)[-260:]
                if b and not smallcaps.why_not(b, count[c]):
                    bars[t], ok[c] = b, t
        queue, n_earn, n_rep = live.small_queue(edgar, ok, bars, since, seen, morning, COMPARE, until=max(prev, since), each=each)
        got = 0
        for (t, c, f, prior), docs in queue:
            if got >= per_day:
                break
            if t in taken:
                continue
            docs = docs or live.try_compare(edgar, f, prior)
            seen.append(f["acc"])
            if docs is None:
                continue
            taken.add(t)
            got += 1
            sample.append({"morning": morning, "ticker": t, "cik": c, "filing": f, "prior": prior, "reused": docs["reused"],
                           "shares": count[c], "cost_pct": smallcaps.cost(bars[t]), "bars_to": prev})
        log(f"{morning}: {len(ok)} qualify, {n_earn} earnings and {n_rep} 10-Q/10-K unread, picked {got}")
    random.Random(SEED).shuffle(sample)
    return sample


def select(root, log=print):
    edgar, data = filings.Edgar(), AlpacaData()
    day, day_filers = datetime.fromisoformat(FIRST), {}
    while (d := day.strftime("%Y-%m-%d")) <= LAST:
        if (f := smallcaps.filers(edgar, d)) is not None:
            day_filers[d] = f
        day += timedelta(days=1)
    names, count = smallcaps.listed(edgar), smallcaps.shares(edgar, SHARES_AS_OF)
    tickers = sorted({names[c] for f in day_filers.values() for c in f if c in names and c in count})
    log(f"{len(day_filers)} filing days, {len(tickers)} listed smaller companies filed something")
    adj = data.daily_bars(tickers + [BENCHMARK], days=300, feed="sip")
    raw = data.daily_bars(tickers, days=45, feed="sip", adjustment="raw")
    sessions = [b[0] for b in adj[BENCHMARK]]
    with ProcessPoolExecutor(4) as pool:
        sample = pick(edgar, sessions, day_filers, names, count, adj, raw, each=lambda items: list(pool.map(compare_one, items)), log=log)
    (root / "sample.json").write_text(json.dumps(sample, indent=0))
    log(f"Sample: {len(sample)} filings, {sum(s['filing']['kind'] == 'earnings' for s in sample)} earnings releases")


RECALL = {"type": "object", "additionalProperties": False, "required": ["known"], "properties": {"known": {
    "type": "array", "maxItems": 12, "items": {"type": "object", "additionalProperties": False,
    "required": ["ticker", "remembers", "what"], "properties": {
        "ticker": {"type": "string", "maxLength": 10}, "remembers": {"type": "boolean"},
        "what": {"type": "string", "maxLength": 200}}}}}}


def read(root, provider, edgar, data, log=print):
    """Quinn on the sample. Restarts carry on where they stopped."""
    sample = json.loads((root / "sample.json").read_text())
    done = {c["symbol"] for c in cb.read_jsonl(root / "calls.jsonl")} | {c["symbol"] for c in cb.read_jsonl(root / "skipped.jsonl")}
    tickers = sorted({s["ticker"] for s in sample})
    adj = data.daily_bars(tickers + [smallcaps.INDEX], days=300, feed="sip")
    raw = data.daily_bars(tickers, days=45, feed="sip", adjustment="raw")
    quinn = Quinn(provider, AGENT)
    if not (root / "recall.json").exists():   # a second guard on the cutoff: ask, without the filings
        asked = tickers[::max(1, len(tickers) // 10)][:10]
        try:
            r = PredictionAgent(AGENT, provider, persona=QUINN)._ask(
                "recall", "From memory only, with no guessing: for each of these stocks, do you remember any results it "
                "reported, or how its share price moved, in November or December 2026? Answer remembers=false unless you "
                f"really do. {', '.join(asked)}", RECALL, {}, lambda r: None)
            (root / "recall.json").write_text(json.dumps(r, indent=1))
            log(f"Remembers {sum(x['remembers'] for x in r['known'])} of {len(asked)} stocks from after the cutoff")
        except (AgentError, ClaudeError) as e:
            log(f"Memory question failed: {e}")
    n = len(cb.read_jsonl(root / "calls.jsonl"))
    for s in sample:
        if n >= READS:
            break
        t, f = s["ticker"], s["filing"]
        if t in done:
            continue
        b = as_known(adj.get(t) or [], raw.get(t) or [], s["bars_to"])[-260:]
        n_iwm = live.numbers([x for x in adj[smallcaps.INDEX] if x[0] <= s["bars_to"]])
        try:
            docs = {**filings.compare(edgar, f, s["prior"]), "old_filed": s["prior"]["filed"]}
            cap, prices = live.small_prices(b, s["shares"], n_iwm, f)
            r = quinn.read(t, f, docs, prices, horizon=smallcaps.HORIZON, against="the Russell 2000", note=SMALL)
        except (filings.FilingError, AgentError) as e:
            log(f"{t} {f['form']} skipped, {e}")
            with (root / "skipped.jsonl").open("a") as out:
                out.write(json.dumps({"symbol": t, "why": str(e)[:200]}) + "\n")
            continue
        except (SpendCapError, ClaudeError) as e:
            log(f"Stopped at {t}: {e}")
            break
        call = live.quinn_call(t, f, s["prior"], docs, r, datetime.fromisoformat(s["morning"] + "T12:37:00+00:00"), "november",
                               horizon=smallcaps.HORIZON, bench=smallcaps.INDEX, cost_pct=s["cost_pct"], cap_usd=round(cap),
                               read_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        with (root / "calls.jsonl").open("a") as out:
            out.write(json.dumps(call) + "\n")
        n += 1
        log(f"{n}. {t} {f['form']} {f['filed']} p={r['p_beat']:.2f} {r['side']}")
    log(f"{n} calls written down")


# ------------------------------------------------------------------ grading

def judge(done, shuffles=20_000):
    """Every number of the report from the settled calls."""
    rows = [(c["entered"], c["lean"], c["excess_pct"], c["cost_pct"], c["p_beat"], c) for c in done if "void" not in c]
    n = len(rows)
    gross = [l * x for _, l, x, *_ in rows]
    net = [g - r[3] for g, r in zip(gross, rows)]
    edge, weeks, days = sum(net) / n, {}, {}
    for i, r in enumerate(rows):
        weeks.setdefault(datetime.fromisoformat(r[0]).isocalendar()[1], []).append(i)
        days.setdefault(r[0], []).append(net[i])
    rng, as_good = random.Random(SEED), 0
    cost = sum(r[3] for r in rows) / n
    for _ in range(shuffles):
        total = 0.0
        for ids in weeks.values():
            sides = [rows[i][1] for i in ids]
            rng.shuffle(sides)
            total += sum(s * rows[i][2] for s, i in zip(sides, ids))
        as_good += total / n - cost >= edge - 1e-9
    groups, means = list(days.values()), []
    for _ in range(5000):
        got = [x for g in rng.choices(groups, k=len(groups)) for x in g]
        means.append(sum(got) / len(got))
    means.sort()
    luck, before = as_good / shuffles, sum(gross) / n
    side = {s: [r[2] for r in rows if r[1] == s] for s in (1, -1)}
    return {"calls": n, "void": len(done) - n, "days": len(days), "edge": edge, "before_costs": before, "luck": luck,
            "low": means[250], "high": means[4749], "right": sum(g > 0 for g in gross) / n, "median": st.median(net),
            "capped": sum(max(-30, min(30, g)) - r[3] for g, r in zip(gross, rows)) / n,
            "beat": (len(side[1]), sum(side[1]) / len(side[1]) if side[1] else None),
            "trail": (len(side[-1]), sum(side[-1]) / len(side[-1]) if side[-1] else None),
            "all": sum(r[2] for r in rows) / n, "spread": st.pstdev(r[2] for r in rows),
            "vs_spy": sum(cb.edge(r[5], "vs_spy_pct") for r in rows) / n,
            "by_week": {f"week of {min(rows[i][0] for i in ids)}": (len(ids), sum(net[i] for i in ids) / len(ids))
                        for ids in weeks.values()},
            "by_kind": {k: (len(v), sum(v) / len(v)) for k in ("8-K", "10-Q", "10-K")
                        if (v := [x for x, r in zip(net, rows) if r[5]["form"] == k])},
            "verdict": "promising" if edge > 0 and luck < 0.10 else "bad sign" if before < 0 else "unclear"}


def grade(root, data, log=print):
    calls = cb.read_jsonl(root / "calls.jsonl")
    bars = data.daily_bars(sorted({c["symbol"] for c in calls} | {BENCHMARK, smallcaps.INDEX}), days=60, feed="sip")
    done = [cb.result(c, bars.get(c["symbol"]) or [], bars[BENCHMARK], bars[smallcaps.INDEX]) for c in calls]
    if None in done:
        raise SystemExit(f"{done.count(None)} call(s) have not run 20 sessions yet; nothing graded")
    (root / "graded.jsonl").write_text("".join(json.dumps(c) + "\n" for c in done))
    g = judge(done)
    (root / "result.json").write_text(json.dumps(g, indent=1))
    pc = lambda x: "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:+.2f}%"  # noqa: E731
    spent = sum(r["cost_usd"] for r in cb.read_jsonl(root / "spend.jsonl"))
    text = "\n".join([
        "# November test", "", f"Verdict by the rules fixed beforehand: **{g['verdict']}**", "",
        f"- Calls graded: {g['calls']} on {g['days']} days ({g['void']} without a price)",
        f"- Edge a call after costs, against the Russell 2000 over 20 sessions: {pc(g['edge'])} (90% range {pc(g['low'])} to {pc(g['high'])})",
        f"- Before costs {pc(g['before_costs'])}; right {g['right']:.0%}; median {pc(g['median'])}; moves capped at 30%: {pc(g['capped'])}",
        f"- Random readers who do as well: {g['luck']:.1%}",
        f"- Called to beat: {g['beat'][0]}, and they moved {pc(g['beat'][1])} against the index",
        f"- Called to trail: {g['trail'][0]}, and they moved {pc(g['trail'][1])}",
        f"- All stocks in the sample: {pc(g['all'])}; typical move either way {g['spread']:.1f}%",
        f"- The same calls against the S&P 500 after costs: {pc(g['vs_spy'])}",
        "- " + "; ".join(f"{k}: {v[0]} calls {pc(v[1])}" for k, v in {**g["by_week"], **g["by_kind"]}.items()),
        f"- Spent: ${spent:.2f}", ""])
    (root / "report.md").write_text(text)
    log(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["select", "read", "grade"])
    ap.add_argument("--root", default="runs/november")
    ap.add_argument("--allow-spend", action="store_true")
    ap.add_argument("--stop-at", type=float, default=BUDGET, help="USD over all runs of this test")
    args = ap.parse_args(argv)
    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    if args.stage == "select":
        if (root / "sample.json").exists():
            raise SystemExit("The sample is already fixed.")
        select(root)
    elif args.stage == "read":
        if (root / "graded.jsonl").exists():
            raise SystemExit("Already graded: no more readings.")
        cap = SpendCap(run_limit=args.stop_at, total_limit=min(args.stop_at, BUDGET), log_path=str(root / "spend.jsonl"))
        read(root, ClaudeProvider(model="claude-opus-5-6", effort="medium", cap=cap, allow_spend=args.allow_spend, max_tokens=8000),
             filings.Edgar(), AlpacaData())
    else:
        grade(root, AlpacaData())


if __name__ == "__main__":
    main()
