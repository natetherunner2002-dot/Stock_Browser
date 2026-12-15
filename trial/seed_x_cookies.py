"""Put X login cookies (env X_AUTH_TOKEN / X_CT0) into Agent Reach's own headless browser via CDP.
Run with Agent Reach's Python: "$(uv tool dir)/agent-reach/bin/python" -I this_file.py"""
import os, sys, time
from agent_reach.runtime import browser, cdp

tok, ct0 = os.environ.get("X_AUTH_TOKEN", "").strip(), os.environ.get("X_CT0", "").strip()
if not (tok and ct0):
    sys.exit("X_AUTH_TOKEN / X_CT0 not set")
browser.ensure_running()
exp = time.time() + 180 * 86400
base = {"domain": ".x.com", "path": "/", "secure": True, "expires": exp}
res = cdp.call("Storage.setCookies", {"cookies": [
    {**base, "name": "auth_token", "value": tok, "httpOnly": True, "sameSite": "None"},
    {**base, "name": "ct0", "value": ct0, "httpOnly": False, "sameSite": "Lax"}]})
names = sorted(c["name"] for c in cdp.cookies("x.com"))
print("setCookies:", "ok" if res is not None else "FAILED", "| x.com cookies now:", names)
sys.exit(0 if {"auth_token", "ct0"} <= set(names) else 1)
