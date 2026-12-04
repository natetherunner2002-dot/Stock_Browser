"""Small helpers so the research package runs on its own (no dependency on predictors/)."""
import json
import os
import re
import urllib.error
import urllib.request


class SchemaError(ValueError):
    pass


_TYPES = {"object": dict, "array": list, "string": str}


def validate(value, schema, path="$"):
    """Minimal JSON Schema check (type, required, minLength, maxLength, items). Raises SchemaError."""
    errors = []
    _check(value, schema, path, errors)
    if errors:
        raise SchemaError("; ".join(errors))
    return value


def _check(v, s, path, errors):
    t = s.get("type")
    if t and not isinstance(v, _TYPES[t]):
        errors.append(f"{path} must be {'an' if t in ('object', 'array') else 'a'} {t}")
        return
    if t == "string":
        if len(v.strip()) < s.get("minLength", 0):
            errors.append(f"{path} must not be empty")
        if len(v) > s.get("maxLength", 10**9):
            errors.append(f"{path} is longer than {s['maxLength']} characters")
    if t == "array":
        for i, item in enumerate(v):
            _check(item, s.get("items", {}), f"{path}[{i}]", errors)
    if t == "object":
        for key in s.get("required", []):
            if key not in v:
                errors.append(f"{path}.{key} is missing")
        for key, sub in s.get("properties", {}).items():
            if key in v:
                _check(v[key], sub, f"{path}.{key}", errors)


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


class TowersSender:
    """Posts events to Agent Towers (TOWERS_URL, comma list; TOWERS_KEY)."""

    def __init__(self, timeout=60):
        self.urls = [u.strip() for u in os.environ.get("TOWERS_URL", "").split(",") if u.strip()]
        self.key = os.environ.get("TOWERS_KEY", "").strip()
        self.timeout, self.sent, self.accepted, self.errors = timeout, 0, 0, []

    def __call__(self, event):
        self.sent += 1
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        for url in self.urls:
            req = urllib.request.Request(url, data=json.dumps(event).encode(), headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as res:
                    self.accepted += json.loads(res.read() or b"{}").get("accepted", 0)
            except urllib.error.HTTPError as e:
                self.errors.append(f"{url}: HTTP {e.code}")
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"{url}: {e}")
