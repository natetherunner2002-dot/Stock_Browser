"""Put the throwaway X account's cookies (env X_AUTH_TOKEN, X_CT0) into Agent Reach's own headless browser.

Run with Agent Reach's Python (x_reach.login does this), never with the repo's:
    <agent-reach python> -I research/x_reach_login.py
Prints only cookie names, never values. Exit 0 when both cookies are in the browser.
"""
import os
import sys
import time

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
names = {c["name"] for c in cdp.cookies("x.com")}
print("X cookies in the Agent Reach browser:", "ok" if {"auth_token", "ct0"} <= names else "MISSING")
sys.exit(0 if res is not None and {"auth_token", "ct0"} <= names else 1)
