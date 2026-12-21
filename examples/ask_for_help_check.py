import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from predictors import coach, lessons, report_feedback
from predictors.chat import GroupChat
from predictors.claude_provider import ClaudeProvider, SpendCap
from predictors.council import council_agents
root = Path("data/daily")
past = lessons.settled_results(root)
failing = coach.struggles(past, report_feedback.load(root), "2026-12-22")
print("failing:", failing)
cap = SpendCap(run_limit=0.30, total_limit=0.30, log_path="/tmp/check.jsonl")
claude = ClaudeProvider(model=coach.MODEL, effort="medium", cap=cap, allow_spend=True, max_tokens=coach.MAX_TOKENS)
AFTER = ("decision", "outcome", "review")
for t, day in (("JBL", "2026-12-16"), ("YUM", "2026-12-15")):
    r = next(x for x in past if x["ticker"] == t and x["outcome"]["date"] == day)
    p = r["proposal"]
    msgs = [m for m in r["chat"] if m["kind"] not in AFTER]   # what the room held before the decision
    case = {"ticker": t, "prior_closes_usd": [p["entry_usd"]], "research": []}
    said = []
    say = lambda a, text, to=None, kind="say": said.append({"agent": a, "to": to or [], "kind": kind, "text": text})
    c = coach.Coach(claude, failing, coach.track_record(past))
    chat = GroupChat("x", t, messages=msgs).transcript()
    out = c.rule(case, p, r["stats"], r["arguments"], r["votes"], chat, None, 50.0)
    print(t, "->", json.dumps(out, indent=1), c.problem, c.rejections)
    print("actual:", r["outcome"]["proposed_trade_pnl_usd"], "| spent", round(cap.run_spent, 4))
r = next(x for x in past if x["ticker"] == "JBL")
pat = ClaudeProvider(effort="medium", cap=cap, allow_spend=True, max_tokens=5000)
bull, _, _ = council_agents(pat)
bull.help = coach.help_block("my weekly grade is D")
p = r["proposal"]
a = bull.argue({"ticker": "JBL", "prior_closes_usd": [p["entry_usd"]], "horizon": p["horizon"], "research": []}, p, r["stats"])
print("Patrick asks:", a["help_question"], "| spent", round(cap.run_spent, 4))
