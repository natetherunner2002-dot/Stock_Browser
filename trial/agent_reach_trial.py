"""Free trial: can Agent Reach's no-login X route (public web search scoped to x.com) stand in for Grok?"""
import json, re, subprocess, sys, time
from datetime import datetime, timezone

TICKERS = ["NVDA", "TSLA", "AAPL", "PLTR", "RBRK", "SMCI"]
HANDLES = json.load(open(sys.argv[1]))["accounts"]
STATUS = re.compile(r"https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/(\d+)")
now = datetime.now(timezone.utc)

def post_time(pid):
    return datetime.fromtimestamp(((int(pid) >> 22) + 1288834675657) / 1000, timezone.utc)

def run(args):
    t = time.time()
    p = subprocess.run(["agent-reach", *args], capture_output=True, text=True, timeout=120)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        out = {"ok": False, "raw": (p.stdout + p.stderr)[-600:]}
    out["_secs"] = round(time.time() - t, 1)
    return out

def summarize(label, out):
    items = (out.get("result") or {}).get("items") or out.get("items") or []
    posts = []
    for it in items:
        m = STATUS.search(str(it.get("url") or ""))
        if m:
            age = (now - post_time(m.group(2))).total_seconds() / 3600
            posts.append({"handle": m.group(1), "age_h": round(age, 1), "url": it.get("url"),
                          "text": str(it.get("text") or it.get("title") or "")[:160]})
    fresh = [p for p in posts if p["age_h"] <= 48]
    row = {"query": label, "ok": out.get("ok"), "secs": out["_secs"], "items": len(items),
           "status_posts": len(posts), "fresh_48h": len(fresh), "backend": out.get("backend") or (out.get("meta") or {}).get("backend"),
           "error": out.get("error") or out.get("raw"), "posts": posts}
    print(f"{label:28s} ok={row['ok']} items={row['items']} posts={row['status_posts']} fresh48h={row['fresh_48h']} {row['secs']}s err={str(row['error'])[:150] if row['error'] else ''}")
    for it in items[:10]:
        print("    ", str(it.get("url"))[:100], "|", str(it.get("published") or it.get("date") or "")[:25])
    return row

rows = []
for t in TICKERS[:3]:
    rows.append(summarize(f"twitter public ${t}", run(["twitter", "search", f"${t}", "--limit", "10", "--backend", "public-web"])))
    time.sleep(3)
for a in HANDLES[4:7]:
    h = a["handle"]
    rows.append(summarize(f"web site:x.com/{h}", run(["web", "search", f"site:x.com/{h}", "--limit", "10"])))
    time.sleep(2)
json.dump(rows, open("trial_out.json", "w"), indent=1)
ok = [r for r in rows if r["ok"]]
print(f"\nSUMMARY: {len(ok)}/{len(rows)} queries ok; posts={sum(r['status_posts'] for r in rows)}; fresh48h={sum(r['fresh_48h'] for r in rows)}")
