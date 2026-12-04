"""JSON schemas for predictions, votes and reviews, plus a small validator.

The schemas are plain JSON Schema, so the same dicts can be passed to any
model that supports structured output (Ollama's "format", OpenAI's
response_format, Claude's tool input_schema). validate() checks the subset of
JSON Schema used here with the standard library only.
"""

DIRECTIONS = ["up", "down", "flat"]
ACTIONS = ["buy", "sell", "abstain"]

# Step 14 of the plan: every reviewed prediction gets one primary category.
# A correct call can still be "lucky_outcome"; a wrong one can be "normal_uncertainty".
FAILURE_CATEGORIES = [
    "sound_reasoning",          # right for the stated reasons
    "lucky_outcome",            # right, but not for the stated reasons
    "normal_uncertainty",       # wrong, reasoning was reasonable; noise
    "overlooked_information",   # wrong, relevant evidence was available but ignored
    "already_priced_in",        # wrong, the news was already reflected in the price
    "flawed_assumption",        # wrong, an explicit assumption turned out false
    "new_information",          # wrong, decisive news arrived after the prediction
    "overconfidence",           # probability far too high for the evidence
    "undetermined",             # not enough evidence to say why
]

_str = {"type": "string", "minLength": 1, "maxLength": 600}
_str_list = {"type": "array", "items": _str, "maxItems": 8}

PREDICTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ticker", "horizon", "direction", "forecast_usd", "expected_return_pct",
                 "probability", "expected_excess_return_pct", "supporting_evidence",
                 "contradicting_evidence", "assumptions", "invalidation_conditions",
                 "action", "summary"],
    "properties": {
        "ticker": {"type": "string", "minLength": 1, "maxLength": 12},
        "horizon": {"type": "string", "minLength": 1, "maxLength": 60},
        "direction": {"type": "string", "enum": DIRECTIONS},
        "forecast_usd": {"type": "number", "exclusiveMinimum": 0},
        "expected_return_pct": {"type": "number", "minimum": -100, "maximum": 1000},
        "probability": {"type": "number", "minimum": 0, "maximum": 1},
        "expected_excess_return_pct": {"type": "number", "minimum": -100, "maximum": 1000},
        "supporting_evidence": {**_str_list, "minItems": 1},
        "contradicting_evidence": _str_list,
        "assumptions": {**_str_list, "minItems": 1},
        "invalidation_conditions": {**_str_list, "minItems": 1},
        "action": {"type": "string", "enum": ACTIONS},
        "summary": {"type": "string", "minLength": 1, "maxLength": 300},
    },
}

VOTE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["candidate", "reason"],
    "properties": {
        "candidate": {"type": "string", "minLength": 1, "maxLength": 64},
        "reason": {"type": "string", "minLength": 1, "maxLength": 600},
    },
}

REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["category", "assumptions_held", "assumptions_failed", "what_was_missed",
                 "confidence_justified", "improvement_hypothesis", "proposed_experiment",
                 "diagnosis_confidence"],
    "properties": {
        "category": {"type": "string", "enum": FAILURE_CATEGORIES},
        "assumptions_held": _str_list,
        "assumptions_failed": _str_list,
        "what_was_missed": {"type": "string", "maxLength": 600},
        "confidence_justified": {"type": "boolean"},
        "improvement_hypothesis": _str,
        "proposed_experiment": _str,
        "diagnosis_confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}


class SchemaError(ValueError):
    """Model output that does not match its schema."""


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


def validate(value, schema, path="$"):
    """Raise SchemaError listing every problem; return value unchanged if it is valid."""
    errors = []
    _check(value, schema, path, errors)
    if errors:
        raise SchemaError("; ".join(errors))
    return value


def _check(v, s, path, errors):
    t = s.get("type")
    if t == "number":
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
            errors.append(f"{path} must be a number")
            return
    elif t and not isinstance(v, _TYPES[t]):
        errors.append(f"{path} must be {'an' if t in ('object', 'array') else 'a'} {t}")
        return
    if "enum" in s and v not in s["enum"]:
        errors.append(f"{path} must be one of {s['enum']}")
    if t == "number":
        if "minimum" in s and v < s["minimum"]:
            errors.append(f"{path} must be >= {s['minimum']}")
        if "maximum" in s and v > s["maximum"]:
            errors.append(f"{path} must be <= {s['maximum']}")
        if "exclusiveMinimum" in s and v <= s["exclusiveMinimum"]:
            errors.append(f"{path} must be > {s['exclusiveMinimum']}")
    if t == "string":
        if len(v.strip()) < s.get("minLength", 0):
            errors.append(f"{path} must not be empty")
        if len(v) > s.get("maxLength", 10**9):
            errors.append(f"{path} is longer than {s['maxLength']} characters")
    if t == "array":
        if len(v) < s.get("minItems", 0):
            errors.append(f"{path} needs at least {s['minItems']} item(s)")
        if len(v) > s.get("maxItems", 10**9):
            errors.append(f"{path} has more than {s['maxItems']} items")
        for i, item in enumerate(v):
            _check(item, s.get("items", {}), f"{path}[{i}]", errors)
    if t == "object":
        props = s.get("properties", {})
        for key in s.get("required", []):
            if key not in v:
                errors.append(f"{path}.{key} is missing")
        for key, item in v.items():
            if key in props:
                _check(item, props[key], f"{path}.{key}", errors)
            elif s.get("additionalProperties") is False:
                errors.append(f"{path}.{key} is not an allowed field")
