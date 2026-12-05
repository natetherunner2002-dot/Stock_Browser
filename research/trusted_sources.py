"""Which X accounts Cameron may treat as sources of fact.

Every post in a report gets a source_tier:

    trusted      the author is on the allowlist (trusted_x_sources.json): news outlets, wires,
                 regulators and exchanges, named analysts, or the ticker's own company accounts
    established  not on the list, but Grok reports a verified account with at least
                 ESTABLISHED_FOLLOWERS followers. Grok's word only (xAI returns no profile data
                 we can check), so these stay facts but are labelled
    unvetted     everything else: small, unverified or unknown accounts, and any post whose
                 named author is not the handle in its link

Limits: xAI gives us the post's link and id but no profile data, and X opens a post under any
handle in the link, so a link's handle is Grok's word too. Requiring author == link handle stops
the simple mix-up (a stranger's post credited to Reuters); it is not proof of authorship.

Facts from unvetted accounts are not facts. mode decides what happens to them:
    downgrade (default)  moved to speculation and marked unconfirmed
    strict               dropped, and unvetted speculation is dropped too
    off                  no filtering (tiers are still recorded)
"""
import json
import os
import re
from pathlib import Path

ESTABLISHED_FOLLOWERS = 100_000
MODES = ("downgrade", "strict", "off")
DEFAULT_PATH = Path(__file__).with_name("trusted_x_sources.json")


def load_allowlist(path=None):
    """{'global': set of lower-case handles, 'company': {TICKER: set}}."""
    data = json.loads(Path(path or os.environ.get("CAMERON_TRUSTED_SOURCES") or DEFAULT_PATH).read_text())
    handles = set()
    for key in ("outlets", "wires_and_official", "analysts"):
        handles |= {h.lstrip("@").lower() for h in data.get(key) or [] if isinstance(h, str)}
    company = {t.upper(): {h.lstrip("@").lower() for h in hs if isinstance(h, str)}
               for t, hs in (data.get("company") or {}).items() if isinstance(hs, list)}
    return {"global": handles, "company": company}


def _url_handle(url):
    m = re.match(r"^https://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/", str(url or ""))
    return m.group(1).lower() if m else ""


def source_tier(item, ticker, allowlist):
    author = str(item.get("author") or "").lstrip("@").lower()
    if author != _url_handle(item.get("url")):
        return "unvetted"  # the named author must be the handle in the post's own link
    if author and (author in allowlist["global"] or author in allowlist["company"].get(ticker.upper(), set())):
        return "trusted"
    followers = item.get("author_followers")
    if item.get("author_verified") is True and isinstance(followers, int) and followers >= ESTABLISHED_FOLLOWERS:
        return "established"
    return "unvetted"


def apply(report, mode=None, allowlist=None):
    """Tag every post with its tier and move or drop facts from unvetted accounts. Changes report in place."""
    mode = (mode or os.environ.get("CAMERON_SOURCE_MODE") or "downgrade").lower()
    if mode not in MODES:
        raise ValueError(f"unknown source mode {mode!r}; use one of {', '.join(MODES)}")
    allowlist = allowlist or load_allowlist()
    ticker = report.get("ticker") or ""
    for key in ("facts", "speculation"):
        for it in report.get(key) or []:
            it["source_tier"] = source_tier(it, ticker, allowlist)

    moved = dropped = 0
    if mode != "off":
        facts, demoted = [], []
        for it in report.get("facts") or []:
            if it["source_tier"] != "unvetted":
                facts.append(it)
            elif mode == "strict":
                dropped += 1
            else:
                it["unconfirmed"] = True
                demoted.append(it)
                moved += 1
        speculation = list(report.get("speculation") or [])
        if mode == "strict":
            dropped += sum(1 for it in speculation if it["source_tier"] == "unvetted")
            speculation = [it for it in speculation if it["source_tier"] != "unvetted"]
        report["facts"], report["speculation"] = facts, demoted + speculation

    posts = (report.get("facts") or []) + (report.get("speculation") or [])
    report["source_check"] = {
        "mode": mode,
        "trusted": sum(1 for i in posts if i["source_tier"] == "trusted"),
        "established": sum(1 for i in posts if i["source_tier"] == "established"),
        "unvetted": sum(1 for i in posts if i["source_tier"] == "unvetted"),
        "facts_downgraded": moved, "dropped": dropped,
    }
    notes = []
    if moved:
        notes.append(f"{moved} claimed fact(s) came from small or unverified accounts and were moved to speculation")
    if dropped:
        notes.append(f"{dropped} post(s) from small or unverified accounts were dropped")
    if mode != "off" and not any(i["source_tier"] == "trusted" for i in report.get("facts") or []):
        notes.append("no fact is confirmed by a trusted outlet or official account")
    if notes:
        report["uncertainty"] = (report.get("uncertainty") or "") + " (Source check: " + "; ".join(notes) + ".)"
    report["source_links"] = list(dict.fromkeys(i["url"] for i in posts))
    return report
