"""Reading headlines: the real ones the old word list got wrong in December 2026, and the traps around them."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from examples.daily_round import cameron_research  # noqa: E402
from predictors import intraday, lessons  # noqa: E402
from predictors.council import Taylor, _for_reading  # noqa: E402
from predictors.dillon_news import reports_from_articles  # noqa: E402
from predictors.headlines import company_names, read, research_lean  # noqa: E402
from predictors.market_data import universe  # noqa: E402
from predictors.providers import _sentiment  # noqa: E402

CASES = [  # ticker, headline, about, lean
    ("CI", "Cigna Executive Vice President Everett Neville to Retire", "company", 0),
    ("AFL", "Aflac Incorporated Announces Departure of CFO Max K. Brodén", "company", 0),
    ("GS", "Goldman Sachs Downgrades Target Corporation to Sell", "other", 0),
    ("TGT", "Goldman Sachs Downgrades Target Corporation to Sell", "company", -1),
    ("MS", "Morgan Stanley Downgrades Bank of America to Hold", "other", 0),
    ("RJF", "Raymond James Adjusts Price Target on Humana", "other", 0),
    ("HUM", "Raymond James Adjusts Price Target on Humana", "company", 0),
    ("ATO", "Umnia Bank Partners with Atos and Backbase for Digital Transformation", "unclear", 0),
    ("JPM", "JPMorgan Global Head of M&A Shares Outlook on AI Infrastructure and Dealmaking", "company", 0),
    ("JNJ", "Johnson & Johnson Announces Phase 2 Results for Bleximenib, an Investigational Menin Inhibitor", "company", 0),
    ("JNJ", "Johnson & Johnson and Bristol Myers Squibb Report Phase 3 Failure for Milvexian", "company", -1),
    ("BMY", "Johnson & Johnson and Bristol Myers Squibb Report Phase 3 Failure for Milvexian", "company", -1),
    ("PNW", "KeyBanc Upgrades Pinnacle West Capital to Overweight", "company", 1),
    ("VZ", "BNP Paribas Downgrades Verizon Communications to Underperform", "company", -1),
    ("UBER", "Wells Fargo Downgrades Uber Technologies to Equalweight", "company", -1),
    ("WFC", "Wells Fargo Downgrades Uber Technologies to Equalweight", "other", 0),
    ("JBL", "Jabil Reports Fiscal Q1 2027 Financial Results and Raises Full-Year Outlook", "company", 1),
    ("IBM", "IBM Lowers Full-Year 2026 Revenue Growth Outlook", "company", -1),
    ("SPGI", "S&P Global Ratings Lowers 2026 Growth Forecast for the Philippines", "other", 0),
    ("NVDA", "NVIDIA Receives Analyst Downgrades Following CEO Resignation", "company", -1),
    ("ZS", "Pomerantz LLP Investigates Zscaler, Inc. for Potential Securities Fraud", "company", 0),
    ("GDDY", "GoDaddy Investigates Claims of Unauthorized Domain Transfer", "company", 0),
    ("DHI", "Raymond James Downgrades D.R. Horton to Underperform", "company", -1),
    ("MDLZ", "Mondelēz International Raises Full-Year Guidance", "company", 1),
    ("DTE", "Fitch Ratings Upgrades Deutsche Telekom to A-", "unclear", 0),
    ("LOW", "Stocks Close Low as Yields Rise", "unclear", 0),
]


def article(headline, *symbols, summary=""):
    return {"headline": headline, "summary": summary, "symbols": list(symbols), "source": "benzinga",
            "created_at": "2026-12-15T14:33:00Z", "url": "https://example.com/a"}


class Reading(unittest.TestCase):
    def test_real_headlines(self):
        for ticker, headline, about, lean in CASES:
            with self.subTest(ticker=ticker, headline=headline):
                r = read(headline, ticker)
                self.assertEqual((r["about"], r["lean"]), (about, lean), r)

    def test_every_scanned_stock_has_a_name(self):
        self.assertEqual([t for t in universe("both") if t not in company_names()], [])

    def test_practice_items_keep_the_old_word_list(self):
        self.assertEqual(research_lean({"finding": "Shares raised on strong growth"}), 3)
        self.assertEqual(research_lean({"finding": "Shares raised on strong growth", "lean": 0}), 0)


class InTheRound(unittest.TestCase):
    STATS = {"direction": "flat"}

    def case(self, ticker, *articles):
        return {"ticker": ticker, "prior_closes_usd": [100, 101, 100], "horizon": "next session close",
                "research": reports_from_articles(list(articles), ticker)}

    def test_dillon_leaves_out_headlines_about_other_companies(self):
        arts = [article("Raymond James Adjusts Price Target on Humana", "RJF",
                        summary="Raymond James has raised its price target on Humana while maintaining a Strong Buy."),
                article("Raymond James Financial Raises Quarterly Dividend", "RJF")]
        self.assertGreater(_sentiment(reports_from_articles(arts, "RJF", everything=True)[0]["finding"]), 0)
        got = reports_from_articles(arts, "RJF")
        self.assertEqual([(r["headline"], r["lean"]) for r in got],
                         [("Raymond James Financial Raises Quarterly Dividend", 1)])

    def test_taylor_no_longer_shorts_on_the_word_executive(self):
        c = self.case("CI", article("Cigna Executive Vice President Everett Neville to Retire", "CI"))
        self.assertLess(_sentiment(c["research"][0]["finding"]), 0)
        self.assertIsNone(Taylor().propose(c, self.STATS))
        c = self.case("PNW", article("KeyBanc Upgrades Pinnacle West Capital to Overweight", "PNW"))
        self.assertEqual(Taylor().propose(c, self.STATS)["side"], "BUY")

    def test_debaters_do_not_see_the_bookkeeping(self):
        c = self.case("PNW", article("KeyBanc Upgrades Pinnacle West Capital to Overweight", "PNW"))
        self.assertEqual(set(_for_reading(c["research"])[0]),
                         {"agent", "ticker", "source", "timestamp", "finding", "uncertainty", "links"})

    def test_all_day_watch_ignores_other_companies_news(self):
        hits = intraday.news_hits([article("Raymond James Downgrades Four Corners Property Trust", "FCPT", "RJF"),
                                   article("Umnia Bank Partnership Deal with Atos", "ATO"),
                                   article("Jabil Raises Full-Year Outlook", "JBL")], ["RJF", "ATO", "JBL"])
        self.assertEqual(sorted(hits), ["JBL"])

    def test_only_camerons_sourced_facts_lean(self):
        post = {"author": "x", "posted_at": "2026-12-15T14:00:00Z", "url": "https://x.com/x/1", "source_tier": "trusted",
                "claim": "KeyBanc upgrades Pinnacle West $PNW to Overweight"}
        items = cameron_research({"ticker": "PNW", "source": "X", "timestamp": "2026-12-15T14:00:00Z",
                                  "finding": "Posts focus on an upgrade.", "uncertainty": "thin", "facts": [
                                      post, {**post, "unconfirmed": True}], "speculation": [post]})
        self.assertEqual([i["lean"] for i in items], [0, 1, 0, 0])

    def test_the_record_keeps_both_readings(self):
        c = self.case("CI", article("Cigna Executive Vice President Everett Neville to Retire", "CI"))
        self.assertEqual(lessons.digest({"case": c})["reading"], {"lean": 0, "old_word_list": -1})


if __name__ == "__main__":
    unittest.main()
