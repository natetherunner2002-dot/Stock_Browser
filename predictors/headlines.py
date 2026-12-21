"""Reading a headline: is it about this company at all, and is it good or bad news for it?

Plain rules, free, no model. They replace the practice word list (providers._sentiment) for real news. That list
matched letters anywhere in the text and never asked who the news was about, so in the first two weeks:

    "Cigna Executive Vice President to Retire"        was a sell ("cut" is inside "Executive")
    "Goldman Sachs Downgrades Target to Sell"         was a sell on Goldman Sachs
    "Raymond James Raises Humana's price target"      was a buy on Raymond James
    "Umnia Bank Partners with Atos" (a French firm)   was a buy on Atmos Energy (ATO)

read(headline, ticker) returns {"about": "company" | "other" | "unclear", "lean": -1 | 0 | 1, "why": ...}.
    other    the company is only the bank or broker rating somebody else: not news about its own stock
    unclear  neither the company's name nor its ticker is in the headline; it may be a different firm
Only a headline about the company can lean, and only on whole phrases; everything else is 0 (neutral).

This decides what a headline says. It is not a claim that trading on it makes money.
"""
import csv
import os
import re
import unicodedata
from functools import lru_cache

NAMES_FILE = os.path.join(os.path.dirname(__file__), "data", "company_names.csv")
_GENERIC = {"the", "inc", "corp", "corporation", "company", "companies", "co", "plc", "ltd", "group", "holdings",
            "holding", "international", "sa", "nv", "ag", "se", "class", "a", "b", "c", "of", "and", "trust", "lp"}
# A first word too common to stand for the company on its own: the first two words must appear together.
_COMMON = {"american", "general", "first", "united", "international", "southern", "public", "applied", "air", "bank",
           "best", "capital", "consolidated", "dollar", "eastman", "global", "home", "host", "huntington", "live",
           "molson", "national", "news", "northern", "old", "digital", "royal", "state", "texas", "west", "western",
           "charles", "martin", "dominion", "delta", "crown", "federal", "extra", "fair", "universal", "ralph",
           "franklin", "arthur", "advanced", "church", "constellation", "alexandria", "quest", "smith", "take",
           "tractor", "stanley", "philip", "baker", "archer", "analog", "becton", "boston", "jack", "norfolk",
           "north", "south", "pacific", "public", "raymond", "wells", "goldman", "morgan", "simon", "sun", "trade",
           "union", "raymond", "las", "essex", "edison", "duke", "fox", "d", "j", "m", "w", "s", "o", "t", "f"}
_ALIASES = {"T": ["AT&T"], "GOOGL": ["Google", "Alphabet"], "GOOG": ["Google", "Alphabet"], "META": ["Meta", "Facebook"],
            "BMY": ["Bristol Myers", "Bristol-Myers", "BMS"], "JNJ": ["Johnson & Johnson", "J&J"], "GS": ["Goldman"],
            "JPM": ["JPMorgan", "J.P. Morgan", "JP Morgan"], "BAC": ["Bank of America", "BofA"], "C": ["Citigroup", "Citi"],
            "PM": ["Philip Morris", "PMI"], "PRU": ["Prudential", "PGIM"], "GE": ["GE Aerospace", "General Electric"],
            "KO": ["Coca-Cola"], "PG": ["Procter & Gamble", "P&G"], "HD": ["Home Depot"], "LOW": ["Lowe's", "Lowes"],
            "MCD": ["McDonald's"], "LLY": ["Eli Lilly", "Lilly"], "MRK": ["Merck"], "RTX": ["RTX", "Raytheon"],
            "MRSH": ["Marsh"], "BRK.B": ["Berkshire"], "AXP": ["American Express", "Amex"], "SYK": ["Stryker"],
            "TMUS": ["T-Mobile"], "BNY": ["BNY", "Bank of New York"], "BK": ["BNY", "Bank of New York"],
            "TGT": ["Target"], "STT": ["State Street"], "MS": ["Morgan Stanley"], "RJF": ["Raymond James"],
            "WFC": ["Wells Fargo"], "SPGI": ["S&P Global"], "BLK": ["BlackRock"], "KKR": ["KKR"], "DHI": ["D.R. Horton", "DR Horton"],
            "DIS": ["Disney"], "BDX": ["BD", "Becton"], "UNH": ["UnitedHealth", "UnitedHealthcare", "Optum"],
            "ADM": ["ADM", "Archer Daniels", "Archer-Daniels"], "BEN": ["Franklin Templeton"], "MCO": ["Moody's"],
            "AJG": ["Gallagher"], "CVS": ["CVS"], "DAL": ["Delta Air"], "CCL": ["Carnival"], "COF": ["Capital One"]}


@lru_cache(maxsize=1)
def company_names():
    with open(NAMES_FILE, encoding="utf-8") as f:
        return {r["symbol"]: r["name"] for r in csv.DictReader(ln for ln in f if not ln.startswith("#"))}


def _plain(text):
    """Straight quotes, no accents: headlines and the names list spell Mondel\u0113z and Est\u00e9e both ways."""
    text = (text or "").replace("\u2019", "'").replace("\u2018", "'")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


@lru_cache(maxsize=2048)
def name_pattern(ticker):
    """Matches the ways a headline names this company, or None when we don't know the company."""
    names = list(_ALIASES.get(ticker, []))
    full = company_names().get(ticker)
    if full:
        full = re.sub(r"\(.*?\)", "", _plain(full)).strip().rstrip(".,")
        names.append(full)
        words = [w for w in re.split(r"[\s,]+", full) if w]
        core = [w for w in words if w.lower().strip(".") not in _GENERIC] or words
        lead = core[0]
        names.append(" ".join(core[:2]) if lead.lower().strip(".") in _COMMON or len(lead) < 3 else lead)
    if not names:
        return None
    alts = "|".join(re.escape(n) for n in sorted(set(names), key=len, reverse=True))
    symbol = re.escape(ticker)
    return re.compile(rf"(?<![\w&])(?:{alts})(?![\w&])|\(\s*{symbol}\s*\)|\${symbol}\b|(?-i:\b{symbol}\b)"
                      if len(ticker) > 2 else rf"(?<![\w&])(?:{alts})(?![\w&])|\(\s*{symbol}\s*\)|\${symbol}\b", re.I)


# An analyst note: "<firm> Upgrades / Downgrades / Adjusts Price Target on <company>".
_RATES = re.compile(r"\b(upgrades|upgraded|downgrades|downgraded|adjusts|raises|raised|lowers|lowered|cuts|trims|boosts|"
                    r"lifts|hikes|slashes|reduces|increases|revises|updates|sets|maintains|reiterates|reaffirms|"
                    r"initiates|initiated|resumes|assumes|starts|keeps)\b", re.I)
_NOTE = re.compile(r"price targets?|\bPT\b|\brating\b|\bcoverage\b|\bupgrade[sd]?\b|\bdowngrade[sd]?\b|\b(?:at|to|with|from) "
                   r"(?:an? )?(?:overweight|underweight|equal[- ]?weight|outperform|underperform|perform|buy|sell|hold|"
                   r"neutral|market perform|sector perform)\b|\bestimates? (?:for|on)\b", re.I)

_GOOD = [
    ("upgrade", r"\bupgrade[sd]?\b"),
    ("raised its outlook", r"\b(?:raise[sd]?|lifts?|lifted|boosts?|boosted|hikes?|hiked|increase[sd]?)\b(?:\W+\w+){0,5}?\W+"
                           r"(?:guidance|outlook|forecasts?|dividend|buyback)\b"),
    ("beat expectations", r"\b(?:beats?|tops?|topped|exceed(?:s|ed)?|surpass(?:es|ed)?)\b(?:\W+[\w-]+){0,5}?\W+"
                          r"(?:estimates?|expectations?|forecasts?|views|consensus)\b|\bearnings beat\b"),
    ("record results", r"\brecord\b(?:\W+[\w-]+){0,3}?\W+(?:revenues?|sales|profits?|earnings|(?:financial )?results|quarter|"
                       r"bookings|orders|backlog|cash flow)\b"),
    ("approval", r"\b(?:fda|ec|european commission|regulatory|ema)\b.{0,40}\b(?:approval|approves|approved|clearance|clears)\b|"
                 r"\b(?:receives?|wins|secures|gains)\b.{0,40}\b(?:approval|clearance)\b"),
    ("good trial", r"\b(?:positive|successful)\b(?:\W+[\w-]+){0,5}?\W+(?:results?|data|trial|study)\b|"
                   r"\bmeets? (?:its |the )?primary endpoint"),
    ("contract win", r"\b(?:wins|awarded|secures|lands)\b(?:\W+[\w$.-]+){0,6}?\W+(?:contract|order|deal)\b"),
    ("stock up on it", r"\b(?:shares?|stock)\b.{0,20}\b(?:surges?|soars?|jumps?|rall(?:y|ies)|climbs?|rises?)\b"),
]
_BAD = [
    ("downgrade", r"\bdowngrade[sd]?\b"),
    ("cut its outlook", r"\b(?:cuts?|lowers?|lowered|slashe[sd]|trims?|trimmed|reduce[sd]?|withdraws?|suspends?)\b"
                        r"(?:\W+\w+){0,5}?\W+(?:guidance|outlook|forecasts?|dividend)\b|\bprofit warning\b"),
    ("missed expectations", r"\bmiss(?:es|ed)?\b(?:\W+[\w-]+){0,5}?\W+(?:estimates?|expectations?|forecasts?|views|"
                            r"consensus)\b|\bearnings miss\b|\b(?:falls?|fell) short\b"),
    ("bad trial", r"\b(?:fail(?:s|ed|ure)?|miss(?:es|ed)?)\b.{0,60}\b(?:trial|study|endpoint|phase)\b|"
                  r"\b(?:trial|study|phase \d)\b.{0,30}\b(?:fail(?:s|ed|ure)?|halted|halts)\b"),
    ("lawsuit or probe", r"\b(?:lawsuit|sues|sued|probe[sd]?|under investigation|investigates|investigation into|indicted|"
                         r"fraud (?:charges|claims?|allegations|probe|case|suit|scheme)|subpoena|antitrust charges|raid(?:s|ed)?)\b"),
    ("recall", r"\brecall(?:s|ed|ing)?\b"),
    ("data breach", r"\b(?:data breach|cyberattack|hacked|ransomware)\b"),
    ("layoffs", r"\blayoffs?\b|\bjob cuts?\b|\bto cut\b.{0,25}\bjobs\b"),
    ("stock down on it", r"\b(?:shares?|stock)\b.{0,20}\b(?:plunges?|tumbles?|sinks?|slides?|falls?|drops?|slumps?)\b"),
]
_GOOD = [(n, re.compile(p, re.I)) for n, p in _GOOD]
_BAD = [(n, re.compile(p, re.I)) for n, p in _BAD]
# Winning against a lawsuit, an ended probe, and so on: the bad word is there but the news isn't bad.
_SOFTENED = re.compile(r"\b(?:dismiss(?:es|ed|al)?|wins?|settle[sd]?|settlement|resolves?|resolved|drops?|dropped|ends?|"
                       r"closes|cleared|overturn(?:s|ed)?|denies)\b", re.I)


# Law firms fishing for clients after any price drop, and rating agencies' views of whole economies: not company news.
_LAW_FIRM = re.compile(r"\b(?:LLP|LLC|P\.C\.|law firm|law offices?|shareholder alert|investor alert|class period|"
                       r"lead plaintiff)\b.*|\binvestors? (?:who|with losses)\b", re.I)
_LEGAL = re.compile(r"\b(?:investigat\w+|fraud|class action|claims?|fiduciary|deadline|lawsuit|violations?)\b", re.I)


def subject(headline, ticker):
    """'company', 'other' (the company only rates somebody else here) or 'unclear' (it isn't named)."""
    pattern, text = name_pattern(ticker), _plain(headline)
    if pattern is None:
        return "company"   # a company we have no name for: trust the news feed's own tag
    m = pattern.search(text)
    if not m:
        return "unclear"
    if _NOTE.search(text):
        verb = _RATES.search(text)
        # The rater comes before the verb. If the company is named only there, somebody else is being rated.
        if verb and m.start() < verb.start() and not pattern.search(text, verb.end()):
            by_someone = re.search(r"\b(?:by|at|from)\s+[A-Z][\w&.]+(?:\s+[A-Z][\w&.]+)*\s*$", text)
            passive = re.search(r"\b(?:is|was|gets?|receives?)(?:\s+(?:an|analyst|two|several|multiple))*\s*$", text[:verb.start()], re.I)
            own_outlook = re.search(r"\b(?:guidance|outlook|forecast|dividend|credit rating|its own)\b", text[verb.end():], re.I)
            if not (by_someone or passive or own_outlook):
                return "other"
    if ticker in ("SPGI", "MCO") and re.match(
            r"(?:S&P Global|Moody's)(?: Investors Service)? (?:Ratings|Analytics|Market Intelligence)\b", text, re.I):
        return "other"   # a rating agency's view of somebody else, or of a country
    return "company"


def read(headline, ticker):
    about = subject(headline, ticker)
    if about != "company":
        return {"about": about, "lean": 0,
                "why": "it rates another company" if about == "other" else "the headline doesn't name this company"}
    text = _plain(headline)
    good = [n for n, p in _GOOD if p.search(text)]
    bad = [n for n, p in _BAD if p.search(text)]
    legal = {"lawsuit or probe", "data breach"}
    if bad and set(bad) <= legal:
        own_probe = re.search(r"\b(?:investigates|sues)\b", text, re.I)
        named = name_pattern(ticker)
        does_it = own_probe and named and named.search(text) and named.search(text).start() < own_probe.start()
        if _SOFTENED.search(text) or does_it or (_LAW_FIRM.search(text) and _LEGAL.search(text)):
            bad = []
    lean = (1 if good else 0) - (1 if bad else 0)
    return {"about": about, "lean": lean, "why": ", ".join(good + bad) or "nothing clearly good or bad"}


def research_lean(item):
    """Which way one research item points: -1, 0 or 1. Items written by the live researchers carry their own
    reading ("lean"); practice cases don't, so they keep the old word list."""
    if "lean" in item:
        return item["lean"]
    from .providers import _sentiment
    return _sentiment(item["finding"])
