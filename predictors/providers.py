"""Provider-independent model interface.

An agent builds a ModelRequest (instructions, prompt, JSON schema, and the
same facts as structured context) and asks a provider for raw text. The agent,
not the provider, parses and validates the reply, so every provider goes
through the same checks.

Providers here cost nothing:
    MockProvider    deterministic stand-in that reasons from the context with
                    simple rules per agent. Used by tests and practice runs.
    OllamaProvider  a model running locally in Ollama (Drew's Qwen 2.5 7B setup).

A paid provider only needs a class with the same generate() method; Claude
is in claude_provider.py, behind a spending cap.
"""
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field

from .headlines import research_lean


@dataclass(frozen=True)
class ModelRequest:
    agent: str           # "Patrick", "Matthew" or "Clayton"
    task: str            # "predict", "vote", "review", "argue", "debate" or "ballot"
    system: str          # the agent's standing instructions
    prompt: str          # the task with its facts, as text
    schema: dict         # JSON Schema the reply must match
    context: dict = field(default_factory=dict)  # the same facts as data (what the agent is allowed to see)


class ModelProvider:
    name = "base"

    def generate(self, request: ModelRequest) -> str:
        """Return the model's raw reply text (expected to be one JSON object)."""
        raise NotImplementedError


class OllamaProvider(ModelProvider):
    """A local Ollama model. Free; needs Ollama running on this computer."""
    name = "ollama"

    def __init__(self, model=None, host=None, timeout=180):
        self.model = model or os.environ.get("OLLAMA_MODEL", "qwen2.5:7b-instruct")
        self.host = (host or os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")).rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        self.timeout = timeout

    def generate(self, request):
        body = {
            "model": self.model,
            "stream": False,
            "format": request.schema,  # Ollama constrains the reply to this JSON Schema
            "options": {"temperature": 0},
            "messages": [{"role": "system", "content": request.system},
                         {"role": "user", "content": request.prompt}],
        }
        req = urllib.request.Request(self.host + "/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as res:
            return json.loads(res.read())["message"]["content"]


# ---------------------------------------------------------------- mock provider

POSITIVE = ("sold out", "sell out", "sellout", "deal", "beat", "raised", "record", "upgrade",
            "partnership", "approval", "approved", "strong", "growth", "ahead of schedule")
NEGATIVE = ("delay", "later than expected", "later-than-expected", "miss", "recall", "lawsuit",
            "downgrade", "cut", "weak", "probe", "investigation", "shortfall", "lowered")


def _sentiment(text):
    t = text.lower()
    return sum(w in t for w in POSITIVE) - sum(w in t for w in NEGATIVE)


def _direction(change_pct, band=0.25):
    return "up" if change_pct > band else "down" if change_pct < -band else "flat"


def _action(direction, probability):
    if direction == "flat" or probability < 0.55:
        return "abstain"
    return "buy" if direction == "up" else "sell"


def _prediction(ctx, change_pct, probability, supporting, contradicting, assumptions, invalidation, summary):
    last = ctx["prior_closes_usd"][-1]
    bench = ctx.get("benchmark_expected_return_pct", 0.0)
    change_pct = round(change_pct, 2)
    direction = _direction(change_pct)
    probability = round(min(0.9, max(0.34, probability)), 2)
    return {
        "ticker": ctx["ticker"], "horizon": ctx["horizon"], "direction": direction,
        "forecast_usd": round(last * (1 + change_pct / 100), 2),
        "expected_return_pct": change_pct, "probability": probability,
        "expected_excess_return_pct": round(change_pct - bench, 2),
        "supporting_evidence": supporting or ["No strong evidence either way."],
        "contradicting_evidence": contradicting, "assumptions": assumptions,
        "invalidation_conditions": invalidation,
        "action": _action(direction, probability), "summary": summary,
    }


def mock_patrick(ctx):
    """Agent A: evidence-based opportunities and event-driven hypotheses."""
    scored = [(r, _sentiment(r["finding"])) for r in ctx["research"]]
    score = sum(s for _, s in scored)
    change = max(-6.0, min(6.0, 1.5 * score))
    return _prediction(
        ctx, change, 0.5 + 0.08 * abs(score),
        [f"{r['agent']}: {r['finding']}" for r, s in scored if s * score > 0],
        [f"{r['agent']}: {r['finding']}" for r, s in scored if s * score < 0],
        ["The reported events are accurate and not yet fully priced in."],
        ["Follow-up reports contradict the original findings."],
        f"{ctx['ticker']} {'+' if change >= 0 else ''}{change:.1f}% on {score:+d} net research signals.")


def mock_matthew(ctx):
    """Agent B: alternative hypotheses, downside risks and market expectations."""
    score = sum(_sentiment(r["finding"]) for r in ctx["research"])
    doubts = [f"{r['agent']}: {r['uncertainty']}" for r in ctx["research"] if r.get("uncertainty")]
    adjusted = score - len(doubts) - 0.5  # assume good news is partly expected already
    change = max(-6.0, min(6.0, 1.0 * adjusted))
    return _prediction(
        ctx, change, 0.5 + 0.05 * abs(adjusted),
        doubts or ["Research gives no clear edge over market expectations."],
        [f"{r['agent']}: {r['finding']}" for r in ctx["research"] if _sentiment(r["finding"]) > 0],
        ["Much of the good news is already expected by the market."],
        ["Confirmed figures show the news beat expectations."],
        f"{ctx['ticker']} {'+' if change >= 0 else ''}{change:.1f}%: {len(doubts)} open doubt(s) outweigh the headlines.")


def mock_clayton(ctx):
    """Market data: recent price trend against the benchmark."""
    closes = ctx["prior_closes_usd"]
    steps = [(b - a) / a * 100 for a, b in zip(closes, closes[1:])] or [0.0]
    avg = sum(steps) / len(steps)
    consistent = all(s > 0 for s in steps) or all(s < 0 for s in steps)
    return _prediction(
        ctx, max(-6.0, min(6.0, avg)), 0.5 + (0.12 if consistent else 0.03),
        [f"Closes moved {' -> '.join(f'{c:g}' for c in closes)} (avg {avg:+.2f}% a session)."],
        [] if consistent else ["The trend changed direction within the window."],
        ["The recent trend persists for one more session."],
        ["The stock closes against the trend in the first hour."],
        f"{ctx['ticker']} momentum {avg:+.2f}% a session.")


def mock_vote(ctx):
    """Vote for the other prediction with the best mix of agreement, probability and evidence."""
    own = ctx["own"]

    def strength(p):
        agrees = p["direction"] == own["direction"]
        return (p["action"] != "abstain", agrees,
                p["probability"] + 0.02 * len(p["supporting_evidence"]) - 0.02 * len(p["contradicting_evidence"]))

    name, best = max(ctx["candidates"].items(), key=lambda kv: strength(kv[1]))
    how = "agrees with my direction" if best["direction"] == own["direction"] else "makes the stronger case"
    return {"candidate": name, "reason": f"{name}'s call ({best['summary']}) {how} at "
                                         f"{best['probability']:.0%} probability."}


def mock_review(ctx):
    p, o = ctx["prediction"], ctx["outcome"]
    correct = o["direction_correct"]
    big_miss = abs(o["return_pct"] - p["expected_return_pct"]) > 2
    if correct and not big_miss:
        category = "sound_reasoning"
    elif correct:
        category = "lucky_outcome"
    elif p["probability"] >= 0.7:
        category = "overconfidence"
    elif abs(o["return_pct"]) < 1:
        category = "normal_uncertainty"
    else:
        category = "undetermined"
    return {
        "category": category,
        "assumptions_held": p["assumptions"] if correct else [],
        "assumptions_failed": [] if correct else p["assumptions"],
        "what_was_missed": "" if correct else "Cannot tell from the available evidence.",
        "confidence_justified": correct and p["probability"] < 0.8,
        "improvement_hypothesis": ("Keep the current weighting; one case is not evidence of skill."
                                   if correct else
                                   f"{ctx['agent']} overweights its main signal when evidence is thin."),
        "proposed_experiment": "Re-run the same prompt on fresh fictional cases with hidden outcomes "
                               "and compare its error with a flat-price baseline.",
        "diagnosis_confidence": 0.3,
    }


def mock_argue(ctx):
    """Bull or bear case for Taylor's proposal, from the research and Clayton's stats."""
    case, prop, stats = ctx["case"], ctx["proposal"], ctx["stats"]
    sign = 1 if prop["side"] == "BUY" else -1
    scored = [(r, research_lean(r) * sign) for r in case["research"]]
    aligned = sum(s for _, s in scored)
    doubts = [f"{r['agent']}: {r['uncertainty']}" for r in case["research"] if r.get("uncertainty")]
    stats_agree = (stats["direction"] == ("up" if sign > 0 else "down"))
    pro = [f"{r['agent']}: {r['finding']}" for r, s in scored if s > 0]
    con = [f"{r['agent']}: {r['finding']}" for r, s in scored if s < 0]
    stats_line = f"Clayton's stats: {stats['summary']}"
    if ctx["role"] == "bull":
        p = 0.5 + 0.08 * aligned + (0.03 if stats_agree else -0.03)
        points = pro + ([stats_line] if stats_agree else []) or ["No strong evidence against the trade."]
        risks = doubts + con + ([] if stats_agree else [stats_line])
        assumptions = ["The reported events are accurate and not yet fully priced in."]
    else:
        p = 0.5 + 0.05 * (aligned - len(doubts) - 0.5) + (0.02 if stats_agree else -0.04)
        points = doubts + con + ([] if stats_agree else [stats_line]) or ["Little edge over market expectations."]
        risks = pro + ([stats_line] if stats_agree else [])
        assumptions = ["Much of the good news is already expected by the market."]
    p = round(min(0.85, max(0.15, p)), 2)
    exp = round((p - 0.5) * 6, 2)
    side = "for" if ctx["role"] == "bull" else "against"
    # Confidence in the analysis: more corroborating reports and a clearer signal help, open doubts hurt.
    confidence = round(min(0.9, max(0.1, 0.35 + 0.1 * len(case["research"]) + 0.05 * abs(aligned)
                                    - 0.05 * len(doubts))), 2)
    worth = confidence >= 0.5 and len(case["research"]) >= 2
    return {"stance": side, "confidence": confidence, "worth_voting": worth,
            "pass_reason": "" if worth else "Too little confirmed information to judge this trade.", "points": points[:6], "risks": risks[:6], "assumptions": assumptions,
            "probability": p, "expected_return_pct": exp,
            **({"help_question": f"What do the numbers say about {prop['symbol']}?"} if ctx.get("needs_help") else {}),
            "summary": f"{ctx['role'].capitalize()} case {side} {prop['side']} {prop['symbol']}: "
                       f"{p:.0%} chance it profits, {len(points)} point(s), {len(risks)} risk(s) admitted."}


def mock_debate(ctx):
    """One debate turn: answer the other side's first point (or their last reply) and move a little toward them."""
    own, other, transcript = ctx["own"], ctx["other"], ctx["transcript"]
    mine = [t for t in transcript if t["speaker"] != _other_speaker(ctx)]
    theirs = [t for t in transcript if t["speaker"] == _other_speaker(ctx)]
    my_p = mine[-1]["probability"] if mine else own["probability"]
    their_p = theirs[-1]["probability"] if theirs else other["probability"]
    target = theirs[-1]["answers_point"] if theirs else (other["points"] or ["their case"])[0]
    my_point = own["points"][min(len(mine), len(own["points"]) - 1)] if own["points"] else "my case"
    new_p = round(min(0.9, max(0.1, my_p + 0.25 * (their_p - my_p))), 2)
    changed = (my_p >= 0.5) != (new_p >= 0.5)
    if ctx["kind"] == "final word":
        reply = (f"Last word: Patrick's answer is fair, but this still matters more to me: \"{my_point[:160]}\" "
                 f"I'm at {new_p:.0%}." if ctx["role"] == "bear" else
                 f"Last word: the worries are real, but \"{my_point[:160]}\" still carries it. I'm at {new_p:.0%}.")
    elif ctx["role"] == "bull":
        reply = (f"Fair worry, but it is not the whole picture. {my_point[:200]} Clayton's numbers don't rule "
                 f"this out, so I'm at {new_p:.0%}.")
    else:
        reply = (f"That point carries less weight than it looks. {my_point[:200]} Until that is settled the "
                 f"trade is a coin flip at best; I'm at {new_p:.0%}.")
    return {"reply": reply, "answers_point": target[:300] or "their case", "probability": new_p,
            "changed_mind": changed}


def _other_speaker(ctx):
    return "Matthew" if ctx["role"] == "bull" else "Patrick"


def mock_ballot(ctx):
    """Yes when the average of both sides' odds clears the bar (the bear's bar is higher).
    After a debate the newest odds from the debate are used."""
    odds = ctx.get("debate_probability")
    avg = (sum(odds.values()) / len(odds) if odds else
           (ctx["own"]["probability"] + ctx["other"]["probability"]) / 2)
    bar = 0.5 if ctx["role"] == "bull" else 0.55
    vote = "yes" if avg >= bar else "no"
    return {"vote": vote, "reason": f"Both cases together give {avg:.0%} odds the trade profits, "
                                    f"{'at or above' if vote == 'yes' else 'below'} my {bar:.0%} bar."}


MOCK_PREDICTORS = {"Patrick": mock_patrick, "Matthew": mock_matthew, "Clayton": mock_clayton}


class MockProvider(ModelProvider):
    """Free, deterministic stand-in for a model.

    It answers from request.context only, which holds exactly what the agent
    is allowed to see. Pass overrides={(agent, task): fn} to script replies,
    including broken ones, in tests.
    """
    name = "mock"

    def __init__(self, overrides=None):
        self.overrides = dict(overrides or {})
        self.calls = []

    def generate(self, request):
        self.calls.append(request)
        fn = self.overrides.get((request.agent, request.task))
        if fn is None:
            fn = {"predict": MOCK_PREDICTORS.get(request.agent, mock_patrick),
                  "vote": mock_vote, "review": mock_review,
                  "argue": mock_argue, "ballot": mock_ballot, "debate": mock_debate}[request.task]
        reply = fn(request.context)
        return reply if isinstance(reply, str) else json.dumps(reply)


def get_provider(name):
    name = (name or "mock").lower()
    if name == "mock":
        return MockProvider()
    if name == "ollama":
        return OllamaProvider()
    raise ValueError(f"Unknown provider {name!r}. Use mock or ollama (paid providers are not enabled).")


def parse_json(text):
    """Pull one JSON object out of a model reply, tolerating ```json fences."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("reply contains no JSON object")
    return json.loads(text[start:end + 1])
