import json
from agent_reach.runtime import browser, cdp
print("browser-level x.com cookies:", sorted(c["name"] for c in cdp.cookies("x.com")))
pg = cdp.call("Network.getCookies", {"urls": ["https://x.com"]}, page=True)
print("page-level:", sorted(c["name"] for c in (pg or {}).get("cookies", [])) if pg else pg)
print("contexts:", cdp.call("Target.getBrowserContexts"))
print("targets:", [(t.get("type"), t.get("url")[:60]) for t in (cdp._json("/json/list") or [])])
