"""Claude as a prediction agent's model (paid), plus routing so only some agents use it.

    ClaudeProvider   calls the Anthropic Messages API (official `anthropic` SDK).
    RoutedProvider   sends chosen agents to one provider and everyone else to another,
                     e.g. Patrick on Claude while Matthew and Clayton stay on the free mock.

The reply is constrained to the task's JSON Schema with structured outputs. The
API cannot enforce length and number limits, so those are stripped from the
schema sent to it; the agent still validates the full schema and retries once
(predictors/agents.py), exactly as with the other providers.

Spending: nothing is paid unless allow_spend=True and ANTHROPIC_API_KEY is set.
A SpendCap refuses a call that could push spending past its per-run or total
limit (summed from runs/claude_spend.jsonl). Set a monthly spend limit in the
Anthropic Console as well; that is the hard stop.

Patrick's thinking is requested as a readable summary. When an `emit` function
is given (the towers sender), each summary is posted to Patrick's tower log as
a "thought" note before his prediction, vote or review appears.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .providers import ModelProvider

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Anthropic list prices, USD per million tokens (input, output), checked 2026-12-05.
# Cache writes cost 1.25x input and cache reads 0.1x input or less; counted at the input rate here
# and below, which only overestimates.
PRICES = {
    "claude-opus-5-6": (4.00, 20.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
FALLBACK_PRICE = (5.00, 25.00)  # a fallback model or unknown model: assume the dearest Opus rate

_UNSUPPORTED = {"minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
                "minItems", "maxItems", "multipleOf"}


class SpendCapError(RuntimeError):
    pass


class ClaudeError(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def price(model):
    return PRICES.get(model, FALLBACK_PRICE)


def estimate_cost(model, usage):
    """USD for one response from its usage numbers (thinking is billed as output)."""
    usage = usage or {}
    tin, tout = FALLBACK_PRICE if usage.get("fell_back") else price(model)
    tokens_in = sum(usage.get(k) or 0 for k in
                    ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return tokens_in * tin / 1e6 + (usage.get("output_tokens") or 0) * tout / 1e6


def limits_hint(schema, path=""):
    """The limits structured outputs cannot enforce, spelled out for the model."""
    hints = []
    for key, sub in (schema.get("properties") or {}).items():
        name = f"{path}{key}"
        if "maxLength" in sub:
            hints.append(f"{name} at most {sub['maxLength']} characters")
        if "maxItems" in sub or "minItems" in sub:
            lo, hi = sub.get("minItems", 0), sub.get("maxItems")
            hints.append(f"{name} {lo} to {hi} items" if hi else f"{name} at least {lo} item(s)")
            if "maxLength" in sub.get("items", {}):
                hints.append(f"each {name} item at most {sub['items']['maxLength']} characters")
        for k, word in (("minimum", ">="), ("maximum", "<="), ("exclusiveMinimum", ">")):
            if k in sub:
                hints.append(f"{name} {word} {sub[k]}")
    return "; ".join(hints)


def api_schema(schema):
    """The schema without the keywords structured outputs cannot enforce (checked locally instead)."""
    if isinstance(schema, dict):
        return {k: api_schema(v) for k, v in schema.items() if k not in _UNSUPPORTED}
    if isinstance(schema, list):
        return [api_schema(v) for v in schema]
    return schema


class SpendCap:
    """Refuses a call when (spent so far + the call's worst case) would pass a limit."""

    def __init__(self, run_limit=1.00, total_limit=10.00, log_path="runs/claude_spend.jsonl"):
        self.run_limit, self.total_limit = run_limit, total_limit
        self.log_path = Path(log_path) if log_path else None
        self.run_spent = 0.0

    def total_spent(self):
        if not self.log_path or not self.log_path.exists():
            return 0.0
        total = 0.0
        for line in self.log_path.read_text().splitlines():
            try:
                total += float(json.loads(line)["cost_usd"])
            except (ValueError, KeyError, TypeError):
                continue
        return total

    def check(self, reserve):
        if self.run_spent + reserve > self.run_limit:
            raise SpendCapError(f"run limit ${self.run_limit:.2f} reached (spent ${self.run_spent:.4f} this run)")
        total = self.total_spent()
        if total + reserve > self.total_limit:
            raise SpendCapError(f"total limit ${self.total_limit:.2f} reached (spent ${total:.4f} so far)")

    def record(self, cost, **details):
        self.run_spent += cost
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a") as f:
                f.write(json.dumps({"at": utc_now(), "cost_usd": round(cost, 6), **details}) + "\n")


class ClaudeProvider(ModelProvider):
    """Claude via the Anthropic Messages API. Paid."""
    name = "claude"

    def __init__(self, api_key=None, model=None, effort=None, cap=None, allow_spend=False,
                 max_tokens=8000, emit=None, client=None):
        self.api_key = (api_key or os.environ.get("ANTHROPIC_API_KEY") or "").strip()
        self.model = model or DEFAULT_MODEL
        self.effort = effort or DEFAULT_EFFORT
        self.cap = cap or SpendCap()
        self.allow_spend, self.max_tokens = allow_spend, max_tokens
        self.emit = emit
        self._client = client
        self.calls = []  # one entry per call: agent, task, model, cost, thinking summary

    @property
    def client(self):
        if self._client is None:
            import anthropic  # imported here so the free mock runs without the SDK installed
            self._client = anthropic.Anthropic(api_key=self.api_key, max_retries=2, timeout=300)
        return self._client

    def worst_case(self, prompt_chars):
        tin, tout = FALLBACK_PRICE  # assume the dearest model in case of a fallback
        return (prompt_chars / 3 + 2000) * tin / 1e6 + self.max_tokens * tout / 1e6

    def generate(self, request):
        if not self.allow_spend:
            raise SpendCapError("paid calls are off; pass --allow-spend to use Claude")
        if not self.api_key and self._client is None:
            raise ClaudeError("ANTHROPIC_API_KEY is not set")
        self.cap.check(self.worst_case(len(request.system) + len(request.prompt)))
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=f"{request.system}\nHard limits (replies over them are rejected): "
                       f"{limits_hint(request.schema)}. Be concise.",
                messages=[{"role": "user", "content": request.prompt}],
                thinking={"type": "adaptive", "display": "summarized"},
                output_config={"effort": self.effort,
                               "format": {"type": "json_schema", "schema": api_schema(request.schema)}},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except Exception as e:  # noqa: BLE001 - the SDK's typed errors all end the call the same way here
            raise ClaudeError(f"Claude request failed: {type(e).__name__}: {str(e)[:300]}") from None

        usage = _usage_dict(response)
        served_by = getattr(response, "model", self.model) or self.model
        fell_back = served_by != self.model or any(
            getattr(i, "type", "") == "fallback_message" for i in (getattr(response.usage, "iterations", None) or []))
        cost = estimate_cost(served_by, {**usage, "fell_back": fell_back})
        self.cap.record(cost, agent=request.agent, task=request.task, model=served_by,
                        input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"))

        thinking = " ".join((getattr(b, "thinking", "") or "").strip() for b in response.content
                            if getattr(b, "type", "") == "thinking").strip()
        text = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text")
        self.calls.append({"agent": request.agent, "task": request.task, "model": served_by,
                           "cost_usd": round(cost, 4), "stop_reason": response.stop_reason, "thinking": thinking})

        if response.stop_reason == "refusal":
            raise ClaudeError(f"Claude declined the {request.task} request")
        if response.stop_reason == "max_tokens":
            raise ValueError(f"reply was cut off at max_tokens={self.max_tokens}")  # the agent retries once
        if thinking and self.emit:
            ticker = (request.context.get("ticker") or request.context.get("own", {}).get("ticker")
                      or request.context.get("prediction", {}).get("ticker")
                      or request.context.get("case", {}).get("ticker")
                      or request.context.get("proposal", {}).get("symbol")
                      or request.context.get("outcome", {}).get("ticker"))
            self.emit({"type": "note", "agent": request.agent, "kind": "thought", "symbol": ticker,
                       "text": f"Thinking ({request.task}, {served_by}): {thinking}"})
        return text


def _usage_dict(response):
    u = getattr(response, "usage", None)
    if u is None:
        return {}
    return {k: getattr(u, k, None) for k in
            ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}


class RoutedProvider(ModelProvider):
    """routes={"Patrick": claude}; agents not listed use `default`."""
    name = "routed"

    def __init__(self, routes, default):
        self.routes, self.default = dict(routes), default

    def generate(self, request):
        return self.routes.get(request.agent, self.default).generate(request)
