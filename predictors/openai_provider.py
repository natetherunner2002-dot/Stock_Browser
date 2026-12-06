"""OpenAI Responses API provider for Matthew's historical test."""

import json
import os
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .claude_provider import SpendCap
from .matthew_budget import MICROS_PER_DOLLAR, RUN_CAP, MatthewBudget


class OpenAIError(RuntimeError):
    pass


class OpenAIProvider:
    def __init__(self, log_path="runs/matthew_openai_spend.jsonl"):
        try:
            self.key = os.environ["OPENAI_API_KEY"]
            self.model = os.environ["MATTHEW_OPENAI_MODEL"]
            self.input_rate = Decimal(os.environ["MATTHEW_INPUT_USD_PER_MILLION"])
            self.output_rate = Decimal(os.environ["MATTHEW_OUTPUT_USD_PER_MILLION"])
        except (KeyError, InvalidOperation) as error:
            raise OpenAIError("Configure Matthew's OpenAI key, model, and model rates.") from error
        if not all(rate.is_finite() and rate > 0 for rate in (self.input_rate, self.output_rate)):
            raise OpenAIError("Matthew's model rates must be positive and finite.")
        self.budget = MatthewBudget()
        self.cap = SpendCap(RUN_CAP / MICROS_PER_DOLLAR, float("inf"), log_path=log_path)
        self.completed_calls = 0

    def post(self, suffix, payload):
        req = Request("https://api.openai.com/v1/responses" + suffix,
                      data=json.dumps(payload).encode(),
                      headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=60) as response:
                return json.load(response)
        except (URLError, TimeoutError) as error:
            if isinstance(error, HTTPError):
                endpoint = "input token count" if suffix else "generation"
                raise OpenAIError(f"OpenAI {endpoint} failed (HTTP {error.code}).") from error
            raise OpenAIError(f"OpenAI request failed ({type(error).__name__}).") from error

    def check_access(self):
        self.post("/input_tokens", {"model": self.model, "input": "Matthew access check"})

    def generate(self, request):
        payload = {
            "model": self.model,
            "instructions": request.system + "\nReturn only JSON matching: " + json.dumps(request.schema),
            "input": "Reply with a JSON object.\n\n" + request.prompt,
        }
        count = self.post("/input_tokens", payload)["input_tokens"]
        output_limit = 4000
        micros = int((count * self.input_rate + output_limit * self.output_rate).to_integral_value(rounding=ROUND_CEILING))
        self.budget.reserve(micros)
        # Reserve before sending, including requests that fail after reaching OpenAI.
        self.cap.record(micros / MICROS_PER_DOLLAR, agent=request.agent, task=request.task, model=self.model)
        response = self.post("", {**payload, "store": False, "max_output_tokens": output_limit,
                                  "reasoning": {"effort": "low"},
                                  "text": {"format": {"type": "json_object"}}})
        if response.get("status") != "completed":
            reason = (response.get("incomplete_details") or {}).get("reason")
            raise OpenAIError(f"Matthew's OpenAI response was incomplete ({reason or 'unknown reason'}).")
        for item in response.get("output", []):
            for part in item.get("content", []):
                if part.get("type") == "output_text":
                    self.completed_calls += 1
                    return part["text"]
        raise OpenAIError("Matthew's OpenAI response contained no answer.")
