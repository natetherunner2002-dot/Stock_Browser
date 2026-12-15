"""Write X login cookies (from env X_AUTH_TOKEN / X_CT0) where Agent Reach looks for a saved twitter session."""
import json, os, sys, time
from pathlib import Path

tok, ct0 = os.environ.get("X_AUTH_TOKEN", "").strip(), os.environ.get("X_CT0", "").strip()
if not (tok and ct0):
    sys.exit("X_AUTH_TOKEN / X_CT0 not set")
root = Path(os.environ.get("AGENT_REACH_HOME") or Path.home() / ".agent-reach")
d = root / "sessions" / "twitter-cloak" / "profile"
d.mkdir(parents=True, exist_ok=True)
for p in (root, root / "sessions", d.parent, d):
    os.chmod(p, 0o700)
exp = time.time() + 180 * 86400
cookies = [{"name": "auth_token", "value": tok, "domain": ".x.com", "path": "/", "secure": True, "httpOnly": True, "expires": exp, "sameSite": "None"},
           {"name": "ct0", "value": ct0, "domain": ".x.com", "path": "/", "secure": True, "httpOnly": False, "expires": exp, "sameSite": "Lax"}]
f = d / "reach-session.json"
fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as fh:
    json.dump({"cookies": cookies}, fh)
print(f"seeded {len(cookies)} cookies at {f}")
