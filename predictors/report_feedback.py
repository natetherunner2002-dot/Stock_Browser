"""Report-card feedback: each agent hears its own weekly grade and how to improve.

The weekly report card (reports/report_card.py --feedback-out, on the claude/report-card branch) writes
report_feedback.json into the daily-rounds folder, next to lessons.json:

    {"rubric": "v1", "week_ending": "2026-12-12",
     "agents": {"Patrick": {"grade": "D", "score": 68,
                            "weakest": [{"metric": "calibration", "value": "Brier 0.258", "score": 59}],
                            "advice": ["..."]}, ...}}

Free (no model calls). Who reads it:
* Patrick, Cameron and OpenAI Matthew get a few lines in their prompts (the same agents that read lessons).
* Every agent, Clayton, Dillon and Taylor included, gets a towers note with its grade and advice.

The advice is about honest habits (state uncertainty, pass when the evidence is thin, keep chances near the
base rate without real evidence), never about gaming a metric. A card older than MAX_AGE_DAYS is ignored so a
missed Saturday doesn't keep feeding a stale grade.
"""
import json
from datetime import date

from .lessons import INJECT

FEEDBACK_FILE = "report_feedback.json"
MAX_AGE_DAYS = 10
MAX_TEXT = 700


def load(root):
    try:
        with open(f"{root}/{FEEDBACK_FILE}") as f:
            fb = json.load(f)
    except (OSError, ValueError):
        return {}
    return fb if isinstance(fb, dict) and isinstance(fb.get("agents"), dict) else {}


def fresh(fb, today):
    """True when the card exists and isn't older than MAX_AGE_DAYS (today: 'YYYY-MM-DD')."""
    try:
        age = (date.fromisoformat(today) - date.fromisoformat(fb["week_ending"])).days
    except (KeyError, TypeError, ValueError):
        return False
    return 0 <= age <= MAX_AGE_DAYS


def _card(fb, agent, today):
    if not fb or not fresh(fb, today):
        return None
    card = fb["agents"].get(agent)
    return card if isinstance(card, dict) and card.get("grade") else None


def _clip(text, n=MAX_TEXT):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _weak_text(card):
    parts = [f"{w['metric'].replace('_', ' ')} ({w.get('value', '')}, scored {round(w.get('score', 0))})"
             for w in card.get("weakest", [])[:2] if isinstance(w, dict) and w.get("metric")]
    return "; ".join(parts)


def prompt_block(fb, agent, today):
    """A few lines for the agent's prompt ('' when there's no fresh card or the agent isn't fed)."""
    if agent not in INJECT:
        return ""
    card = _card(fb, agent, today)
    if not card:
        return ""
    head = (f"Your weekly report card (week ending {fb['week_ending']}, rubric {fb.get('rubric', 'v1')}): "
            f"{card['grade']} ({round(card.get('score', 0))}/100; a coin flip scores about 60, A is 90+).")
    weak = _weak_text(card)
    lines = [head] + ([f"Weakest: {weak}."] if weak else [])
    lines += [f"- {_clip(a, 300)}" for a in card.get("advice", [])[:3]]
    lines.append("Improve by being honest about what you know, not by sounding more certain. Today's evidence comes first.")
    return "\n".join(lines)


def towers_notes(fb, today):
    """One towers note per graded agent (all agents, fed or not)."""
    if not fb or not fresh(fb, today):
        return []
    notes = []
    for agent, card in sorted(fb["agents"].items()):
        if not isinstance(card, dict) or not card.get("grade"):
            continue
        weak = _weak_text(card)
        advice = " ".join(card.get("advice", [])[:2])
        tail = "" if agent in INJECT else " (shown only; not fed to the agent's prompt)"
        text = (f"Report card, week ending {fb['week_ending']}: {card['grade']} ({round(card.get('score', 0))})"
                f"{tail}." + (f" Weakest: {weak}." if weak else "") + (f" To improve: {advice}" if advice else ""))
        notes.append({"type": "note", "agent": agent, "kind": "report", "text": _clip(text, 1400)})
    return notes


def join(*blocks):
    return "\n\n".join(b for b in blocks if b)
