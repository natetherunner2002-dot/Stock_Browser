"""New earnings reports and quarterly/annual filings from SEC EDGAR (free, no key), next to the previous one.

Two kinds of document:
    earnings   an 8-K with item 2.02 (results of operations): its press release (exhibit 99), compared with the
               release from the quarter before
    report     a 10-Q or 10-K, compared with the last filing of the same form; only the sentences that are new
               or gone are kept, because most of a filing is copied from the last one

Everything here is plain code. predictors/filing_reader.py has the model that reads the result.
"""
import html
import json
import os
import re
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"
FORMS = ("10-Q", "10-K")
MAX_NEW, MAX_OLD = 45_000, 25_000   # characters given to the reader (about 11k and 6k tokens)


class FilingError(RuntimeError):
    pass


class Edgar:
    """GETs from sec.gov, under its limit of 10 requests a second. The SEC refuses scripts that don't give a contact
    address (HTTP 403), so SEC_CONTACT must hold a real email. It is a repo secret and is only ever sent to sec.gov."""

    def __init__(self, opener=None, pause=0.13, contact=None):
        self.contact = (os.environ.get("SEC_CONTACT", "") if contact is None else contact).strip()
        self.opener, self.pause, self._last = opener or urllib.request.urlopen, pause, 0.0

    def get(self, url, tries=3):
        if not self.contact:
            raise FilingError("the SEC needs a contact email (add the repo secret SEC_CONTACT)")
        headers = {"User-Agent": f"stock-research-script/1.0 {self.contact}", "Accept-Encoding": "identity"}
        for k in range(tries):
            wait = self.pause - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            try:
                with self.opener(urllib.request.Request(url, headers=headers), timeout=60) as r:
                    return r.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as e:
                if e.code in (403, 404) or k == tries - 1:
                    raise FilingError(f"SEC HTTP {e.code}: {url}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if k == tries - 1:
                    raise FilingError(f"SEC unreachable: {e}") from None
            time.sleep(2 * (k + 1))

    def ciks(self):
        """{ticker: CIK}; share classes use a dot like the rest of the repo (BRK.B)."""
        return {r["ticker"].upper().replace("-", "."): int(r["cik_str"])
                for r in json.loads(self.get(TICKERS_URL)).values()}

    def filings(self, cik):
        """The company's recent earnings 8-Ks, 10-Qs and 10-Ks, newest first."""
        d = json.loads(self.get(SUBMISSIONS.format(cik=cik)))
        r, out = d["filings"]["recent"], []
        for i, form in enumerate(r["form"]):
            if form in FORMS or (form == "8-K" and "2.02" in (r["items"][i] or "").split(",")):
                out.append({"cik": cik, "form": form, "kind": "earnings" if form == "8-K" else "report",
                            "filed": r["filingDate"][i], "accepted": r["acceptanceDateTime"][i],
                            "acc": r["accessionNumber"][i], "doc": r["primaryDocument"][i],
                            "sic": str(d.get("sic") or "")})
        return out

    def text(self, f):
        base = ARCHIVE.format(cik=f["cik"], acc=f["acc"].replace("-", ""))
        if f["kind"] == "earnings":
            return exhibit_99(self.get(base + f["acc"] + ".txt"))
        return to_text(self.get(base + f["doc"]))


def link(f):
    return ARCHIVE.format(cik=f["cik"], acc=f["acc"].replace("-", "")) + f["acc"] + "-index.htm"


def new_filings(edgar, tickers, since, seen=(), log=print):
    """[(ticker, filing, the comparable one before it or None)] filed on or after `since` and not in `seen`."""
    ciks, out, failed, done = edgar.ciks(), [], [], set()
    for t in tickers:
        cik = ciks.get(t)
        if cik is None or cik in done:   # two share classes of one company (GOOG/GOOGL): read it once
            continue
        done.add(cik)
        try:
            fs = edgar.filings(cik)
        except (FilingError, KeyError, ValueError) as e:
            failed.append(f"{t} ({e})")
            continue
        for i, f in enumerate(fs):
            if f["filed"] < since:
                break
            if f["acc"] not in seen:
                out.append((t, f, next((p for p in fs[i + 1:] if p["form"] == f["form"] and p["filed"] < f["filed"]), None)))
    log(f"SEC: checked {len(done)} companies, {len(out)} new filing(s) since {since}"
        + (f"; {len(failed)} failed: {', '.join(failed[:5])}" if failed else ""))
    if done and len(failed) > len(done) / 2:
        raise FilingError(f"most companies failed: {failed[0]}")
    return out


# ------------------------------------------------------------------ text

class _Text(HTMLParser):
    BLOCK = {"p", "div", "tr", "br", "li", "h1", "h2", "h3", "h4", "h5", "table", "title"}
    SKIP = {"script", "style", "ix:header"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in self.SKIP
        if tag in self.BLOCK:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        self.skip = max(0, self.skip - (tag in self.SKIP))
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data.replace("\n", " "))


def to_text(markup):
    p = _Text()
    p.feed(markup)
    text = "".join(p.parts).replace("\xa0", " ")
    lines = (re.sub(r"\s+", " ", ln).strip() for ln in text.split("\n"))
    return "\n".join(ln for ln in lines if ln)


def exhibit_99(submission):
    """The press release: every EX-99.x text document in the full submission file, joined."""
    out = []
    for doc in re.findall(r"<DOCUMENT>(.*?)</DOCUMENT>", submission, re.S):
        kind = re.search(r"<TYPE>([^\s<]+)", doc)
        name = re.search(r"<FILENAME>([^\s<]+)", doc)
        if kind and kind[1].upper().startswith("EX-99") and name and name[1].lower().endswith((".htm", ".html", ".txt")):
            body = re.search(r"<TEXT>(.*?)</TEXT>", doc, re.S)
            if body:
                out.append(to_text(body[1]) if not name[1].lower().endswith(".txt") else html.unescape(body[1]))
    return "\n\n".join(out)


def sentences(text):
    out = []
    for line in text.split("\n"):
        out += [s.strip() for s in re.split(r"(?<=[.;!?])\s+(?=[A-Z(\"“])", line)]
    return [s for s in out if len(s) >= 40 and sum(c.isalpha() for c in s) > len(s) / 2]


def _key(sentence):
    """A sentence without its numbers and dates, so 'rose 4% to $2.1 billion' matches last quarter's version."""
    s = re.sub(r"\b(january|february|march|april|may|june|july|august|september|october|november|december|first|second|"
               r"third|fourth|three|six|nine|twelve)\b", "", sentence.lower())
    return re.sub(r"[^a-z]+", " ", s).strip()


def changes(new, old):
    """(sentences only in the new filing, sentences dropped from the old one, share of the new text that is reused)."""
    ns, os_ = sentences(new), sentences(old)
    nk, ok = {_key(s) for s in ns}, {_key(s) for s in os_}
    added = [s for s in dict.fromkeys(ns) if _key(s) not in ok]
    gone = [s for s in dict.fromkeys(os_) if _key(s) not in nk]
    return added, gone, round(sum(_key(s) in ok for s in ns) / len(ns), 3) if ns else None


def discussion_first(text):
    """A 10-Q/10-K with management's discussion moved to the front, so a long filing is never cut before it."""
    lines = text.split("\n")
    starts = [i for i, ln in enumerate(lines) if len(ln) < 160 and re.search(r"management.s discussion and analysis", ln, re.I)]
    best = (0, 0)
    for i in starts:   # the table of contents and cross-references also match; the real section is the longest
        end = next((j for j in range(i + 1, len(lines)) if len(lines[j]) < 160 and
                    re.search(r"quantitative and qualitative disclosures? about market risk", lines[j], re.I)), len(lines))
        if end - i > best[1] - best[0]:
            best = (i, end)
    a, b = best
    return "\n".join(lines[a:b] + lines[:a] + lines[b:])


def clip(text, limit):
    return text if len(text) <= limit else text[:limit] + f"\n[cut here: {len(text) - limit:,} more characters]"


def compare(edgar, filing, prior):
    """What the reader gets: {"new", "old", "reused"}. Raises FilingError when there is no usable text."""
    new = edgar.text(filing)
    if len(new) < 1500:
        raise FilingError(f"only {len(new)} characters of text")
    old = edgar.text(prior) if prior else ""
    if filing["kind"] == "report" and old:
        added, gone, reused = changes(discussion_first(new), discussion_first(old))
        return {"new": clip("\n".join(added), MAX_NEW), "old": clip("\n".join(gone), MAX_OLD), "reused": reused}
    return {"new": clip(new, MAX_NEW), "old": clip(old, MAX_OLD), "reused": None}
