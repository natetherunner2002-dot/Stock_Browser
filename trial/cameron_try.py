"""Free check of Cameron's Agent Reach path (paid Grok calls are off: allow_spend=False)."""
import json, os, sys
sys.path.insert(0, os.getcwd())
from research import cameron_x, x_reach
os.environ.setdefault("X_SOURCE", "reach")
for t in sys.argv[1:]:
    p = cameron_x.get_x_provider("grok", allow_spend=False)
    try:
        rep = p.report(t)
        print(f"{t}: provider={rep.get('provider')} facts={len(rep.get('facts', []))} spec={len(rep.get('speculation', []))}")
        print("   finding:", rep.get("finding", "")[:300])
        for it in (rep.get("facts", []) + rep.get("speculation", []))[:4]:
            print("   -", it["posted_at"], "@" + it["author"], it.get("source_tier"), it["claim"][:120])
    except Exception as e:
        print(f"{t}: {type(e).__name__}: {e}")
print("account_down:", x_reach.FallbackXProvider.account_down)
