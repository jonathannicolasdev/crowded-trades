"""Tests for the library and the explanations. No network, no Qdrant server and no AI are needed."""
import re
import sys
import zlib
from datetime import date
from pathlib import Path

import httpx
import pytest
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams

sys.path.insert(0, str(Path(__file__).parent.parent))
import explain  # noqa: E402
import figures  # noqa: E402
import library  # noqa: E402
import save_prices  # noqa: E402

TEXT = "We operate an online marketplace that connects buyers and sellers across Southeast Asia and we earn fees from merchants."
RISK = "Intense competition from larger rivals and changing regulation could harm our business and reduce what merchants pay us."


def fake_embed(texts):
    """Same words, same direction. Enough to test searching."""
    vectors = []
    for text in texts:
        v = [0.001] * 384
        for word in re.findall(r"[a-z]{4,}", text.lower()):
            v[zlib.crc32(word[:5].encode()) % 384] += 1
        vectors.append(v)
    return vectors


@pytest.fixture
def shelf(monkeypatch, tmp_path):
    client = QdrantClient(":memory:")
    client.create_collection(library.COLLECTION, vectors_config=VectorParams(size=384, distance=Distance.COSINE))
    monkeypatch.setattr(library, "qdrant", lambda: client)
    monkeypatch.setattr(library, "embed", fake_embed)
    monkeypatch.setattr(library, "COMPANIES", tmp_path / "companies.json")
    monkeypatch.setattr(library.time, "sleep", lambda _: None)
    monkeypatch.setattr(figures, "FOLDER", tmp_path / "figures")
    return client


def company(**more):
    return {"kind": "company", "document": "K1", "form": "20-F", "filed": "2026-04-20", "url": "https://www.sec.gov/x", "fund": None,
            "cusip": "C1", "ticker": "SE", "company": "Sea Ltd", **more}


def test_page_text_skips_hidden_parts_and_tables_are_left_out():
    html = ("<html><head><title>no</title><style>no</style></head><body><ix:header><div>hidden <br>data</div></ix:header>"
            f"<div style='display: none'><p>secret</p></div><p>{TEXT}<br/></p><table><tr><td>1,234</td><td>5,678</td></tr></table>"
            f"<p>Item&nbsp;3</p><p>{RISK}</p></body></html>")
    text = library.html_text(html)
    assert not re.search("no|hidden|secret|data", text.replace(TEXT, "").replace(RISK, ""))
    assert any(TEXT in p for p in library.passages(text))
    assert library.passages("2024 2023 2022\n\n1,000 2,000 3,000 4,000 5,000 6,000 7,000 8,000 9,000 1,100 1,200 1,300") == []


THIRTEEN_D = b"""<?xml version="1.0"?><edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13D"><formData><reportingPersons>
<reportingPersonInfo><reportingPersonCIK>0000000007</reportingPersonCIK></reportingPersonInfo></reportingPersons><items1To7><item4>
<transactionPurpose>The Reporting Persons purchased the Shares because they believed the Shares were undervalued and an attractive investment opportunity.</transactionPurpose>
</item4></items1To7></formData></edgarSubmission>"""


def test_collecting_one_stock(shelf):
    asked = []
    table = {"accessionNumber": ["13D-1", "Q-1", "13D-2", "K-1", "K-0"], "filingDate": [str(date.today())] * 2 + ["2001-01-01"] + ["2026-04-20", "2025-04-20"],
             "form": ["SCHEDULE 13D/A", "10-Q", "SCHEDULE 13D", "10-K", "10-K"],
             "primaryDocument": ["xslSCHEDULE_13D_X02/primary_doc.xml", "q.htm", "xsl/primary_doc.xml", "k.htm", "old.htm"]}

    def answer(request):
        url = str(request.url)
        asked.append(url)
        if url == library.TICKERS:
            return httpx.Response(200, json={"0": {"cik_str": 99, "ticker": "BRK-B", "title": "Berkshire"}})
        if "submissions" in url:
            return httpx.Response(200, json={"filings": {"recent": table}})
        if "companyfacts" in url:
            return httpx.Response(404)
        return httpx.Response(200, content=THIRTEEN_D) if "primary_doc" in url else httpx.Response(200, text=f"<p>{TEXT}</p>")

    sec = library.Sec(httpx.Client(transport=httpx.MockTransport(answer)))
    lines = library.collect(sec, "C1", "BRKB", {"7": "Fund Seven"})
    assert "https://data.sec.gov/submissions/CIK0000000099.json" in asked
    assert "https://www.sec.gov/Archives/edgar/data/99/13D1/primary_doc.xml" in asked  # the data, not the styled copy
    assert not any("old.htm" in u or "13D2" in u for u in asked)  # older annual report and very old 13D
    found = {d["form"]: d for d in library.documents(cusip="C1")}
    assert set(found) == {"10-K", "10-Q", "SCHEDULE 13D/A"}
    assert found["SCHEDULE 13D/A"]["fund"] == "Fund Seven" and found["SCHEDULE 13D/A"]["url"].endswith("xslSCHEDULE_13D_X02/primary_doc.xml")
    before = shelf.count(library.COLLECTION).count
    assert any("already here" in line for line in library.collect(sec, "C1", "BRKB", {"7": "Fund Seven"}))
    assert shelf.count(library.COLLECTION).count == before
    assert len(lines) == 3


def test_a_13d_from_someone_else_is_ignored():
    people, purpose = library.read_13d(THIRTEEN_D)
    assert people == {"7"} and "undervalued" in purpose


def test_a_new_company_uses_its_prospectus():
    def row(form, day):
        return {"form": form, "filingDate": day, "primaryDocument": "x", "accessionNumber": form}
    assert [f["form"] for f in library.company_reports([row("10-Q", "2026-11-01"), row("424B4", "2026-09-01")])] == ["424B4", "10-Q"]
    assert [f["form"] for f in library.company_reports([row("10-K", "2026-11-01"), row("10-Q", "2026-08-01")])] == ["10-K"]


def test_letters_need_a_fund_and_a_date(shelf, tmp_path, monkeypatch):
    monkeypatch.setattr(library, "LETTERS", tmp_path)
    (tmp_path / "Greenlight 2026-10-20.txt").write_text(f"{TEXT} We bought Sea Limited because its marketplace keeps gaining sellers.")
    (tmp_path / "notes.txt").write_text(TEXT)
    lines = library.add_letters(["Greenlight (DME Capital)", "TCI"])
    assert "1 passages" in lines[0] and "skipped" in lines[1]
    found = explain.fund_sources("C1", "Sea Ltd", "SE", ["Greenlight (DME Capital)"])
    assert found[0]["filed"] == "2026-10-20" and found[0]["fund"] == "Greenlight (DME Capital)"
    assert explain.fund_sources("C1", "Sea Ltd", "SE", ["TCI"]) == []  # only funds that own it


@pytest.mark.parametrize("text, company, ticker, expected", [
    ("We like the sea and the sun", "Sea Ltd", "SE", False), ("Shares of Sea Limited rose", "Sea Ltd", "SE", True),
    ("Our position in Mastercard grew", "MASTERCARD INC", "MA", True), ("We bought Example (NYSE: MA)", "MASTERCARD INC", "MA", True),
    ("It was a good year", "MASTERCARD INC", "MA", False)])
def test_which_company_a_letter_is_about(text, company, ticker, expected):
    assert explain.mentions(text, company, ticker) is expected


SOURCES = [company(text=TEXT, order=0), company(text=RISK + " It began during COVID-19.", order=1)]


@pytest.mark.parametrize("sentence, reason", [
    ("The company runs an online marketplace for buyers and sellers.", "no source"),
    ("The company runs an online marketplace for buyers and sellers [9].", "no source"),
    ("The marketplace connects 50 thousand buyers and sellers [1].", "number"),
    ("The marketplace earns fees of five percent from merchants [1].", "number"),
    ("Merchants joined the marketplace in 2024 [1].", "number"),
    ("The firm manufactures rockets for lunar exploration missions [1].", "not in source")])
def test_bad_sentences_are_removed(sentence, reason):
    kept, removed = explain.check(sentence, SOURCES)
    assert kept == [] and removed[reason] == 1


def test_good_sentences_are_kept():
    kept, removed = explain.check("**It** runs an online marketplace that connects buyers and sellers. [1] Competition and regulation could harm it since COVID-19 [1, 2].\nNOT FOUND", SOURCES)
    assert [s["sources"] for s in kept] == [[1], [1, 2]] and sum(removed.values()) == 0
    assert explain.check("Merchants pay fees to the marketplace.. [1]", SOURCES)[0][0]["sources"] == [1]
    assert kept[0]["text"] == "It runs an online marketplace that connects buyers and sellers."


def test_a_whole_explanation(shelf):
    library.add(company(), f"<p>{TEXT}</p>\n\n{RISK}")
    asked = []

    def ai(question, sources):
        asked.append(question)
        return "The marketplace connects buyers and sellers in Southeast Asia [1]. It made 9 billion dollars [1]."

    parts = list(explain.explain("C1", "SE", ["Fund Seven"], ai))
    assert [p["section"] for p in parts] == ["funds", "business", "now", "appeal", "risks"]
    assert parts[0]["found"] == 0 and len(asked) == 4  # nothing from the funds, so the AI isn't asked to guess
    assert [p["section"] for p in explain.explain("C1", "SE", [], ai)] == ["business", "now", "appeal", "risks"]  # nobody owns it
    assert parts[1]["sentences"][0]["sources"] == [1] and parts[1]["removed"] == {"number": 1}
    assert parts[1]["sources"][0]["filed"] == "2026-04-20"
    assert parts[2]["sources"] == [] and parts[2]["sentences"][0]["sources"] == [1]  # the same passage keeps its number


def test_ai_problems_become_clear_messages(monkeypatch):
    def refuse(*args, **kwargs):
        raise httpx.ConnectError("no")
    monkeypatch.setattr(explain.httpx, "post", refuse)
    with pytest.raises(explain.AIUnavailable, match="Open the Ollama app"):
        explain.ask_ai("?", SOURCES)
    monkeypatch.setattr(explain.httpx, "post", lambda *a, **k: httpx.Response(404))
    with pytest.raises(explain.AIUnavailable, match="ollama pull"):
        explain.ask_ai("?", SOURCES)


def test_price_days_stay_inside_the_free_two_years():
    days = save_prices.days_to_get(date(2027, 1, 1))
    assert days[0] >= date(2025, 1, 2) and days[-1] == date(2026, 12, 29) and all(d.weekday() < 5 for d in days)


def test_a_newer_report_replaces_the_old_one(shelf):
    library.add(company(document="OLD"), TEXT)
    table = {"accessionNumber": ["NEW"], "filingDate": ["2026-12-01"], "form": ["10-K"], "primaryDocument": ["k.htm"]}
    web = httpx.MockTransport(lambda r: httpx.Response(200, json={"0": {"cik_str": 9, "ticker": "SE", "title": "Sea Ltd"}} if str(r.url) == library.TICKERS
                              else {"filings": {"recent": table}}) if "json" in str(r.url) else httpx.Response(200, text=f"<p>{RISK}</p>"))
    library.collect(library.Sec(httpx.Client(transport=web)), "C1", "SE", {})
    assert [d["document"] for d in library.documents(cusip="C1")] == ["NEW"]
    assert library.ready() == {"C1": 1}


def report(topic):
    return "".join(f"<p>{topic} {n}: the group sells {topic} connectors to makers of phones, cars and aircraft in many countries, and customers keep asking for more of them.</p>"
                   for n in ["alpha", "beta", "gamma", "delta", "omega", "sigma"])


ANNUAL = f"""<table><tr><td><p>Item 1.</p></td><td><p>Business</p></td><td>2</td></tr><tr><td>Item 1A.</td><td>Risk Factors</td><td>12</td></tr><tr><td>Item 7.</td><td>Results</td></tr></table>
<p>PART I</p><p>Item 1. Business</p>{report("business")}<p>Item 1. Business (continued)</p>{report("market")}<p>For more, read Item 1A. Risk Factors herein.</p>{report("rival")}
<p><b>Item&nbsp;1A.</b> Risk Factors</p>{report("danger")}{report("threat")}<p>Item 1B. Unresolved Staff Comments</p><p>None</p>
<p>ITEM 7. MANAGEMENT'S DISCUSSION</p>{report("results")}{report("growth")}<p>The group recognizes revenue when it transfers control of the goods to the customer, as the contract with that customer says it should.</p>
<p>Item 8. Financial Statements</p>{report("accounting")}{report("lease")}"""


def test_a_report_is_split_into_its_chapters(shelf):
    text = library.html_text(ANNUAL)
    found = library.chapters(text, "10-K")
    assert set(found) == {"business", "risks", "results"}  # the table of contents has the same headings
    assert "market" in found["business"] and "rival" in found["business"] and "danger" not in found["business"]
    library.add(company(form="10-K"), text)
    kept = library.everything(cusip="C1")
    assert {p["chapter"] for p in kept} == {"business", "risks", "results"}
    assert not any("accounting" in p["text"] or "transfers control" in p["text"] for p in kept)
    assert library.chapters(f"Item 1A of this report\n\n{TEXT}", "10-K") == {} == library.chapters(text, "424B4")


def test_each_question_gets_its_own_chapter(shelf):
    library.add(company(form="10-K"), library.html_text(ANNUAL))
    seen = []
    list(explain.explain("C1", "SE", [], lambda question, sources: seen.append({s["chapter"] for s in sources}) or "NOT FOUND"))
    assert seen == [{"business"}, {"results"}, {"business"}, {"risks"}]


def fact(start, end, value, filed, form="10-K"):
    return {"start": start, "end": end, "val": value, "filed": filed, "accn": "0001104659-26-013549", "form": form}


def test_sales_and_profit_come_from_the_companys_figures(monkeypatch, tmp_path):
    """Amphenol's real numbers, as the SEC publishes them."""
    monkeypatch.setattr(figures, "FOLDER", tmp_path)
    old = [fact("2017-01-01", "2017-12-31", 7_011_300_000, "2018-02-21")]
    sales = [fact("2024-01-01", "2024-12-31", 15_000_000_000, "2025-02-07"), fact("2024-01-01", "2024-12-31", 15_222_700_000, "2026-02-11"),  # as if corrected later
             fact("2025-01-01", "2025-12-31", 23_094_700_000, "2026-02-11"), fact("2025-01-01", "2025-09-30", 16_656_000_000, "2025-10-24", "10-Q"),
             fact("2025-07-01", "2025-09-30", 6_194_400_000, "2025-10-24", "10-Q"), fact("2026-07-01", "2026-09-30", 10_229_700_000, "2026-10-30", "10-Q")]
    profit = [fact("2025-01-01", "2025-12-31", 4_270_300_000, "2026-02-11"), fact("2025-01-01", "2025-12-31", 4_270_000_000, "2026-04-08", "DEF 14A")]
    facts = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": old}}, "NetIncomeLoss": {"units": {"USD": profit}},
                                   "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": sales}}}}}
    found = figures.save("C1", facts, 820313)
    assert [y["sales"] for y in found["years"]] == [15_222_700_000, 23_094_700_000]  # the label that stopped in 2017 is not mixed in
    assert found["years"][-1]["profit"] == 4_270_300_000  # not the rounded copy in the proxy statement
    assert found["words"] == ["In the year to December 2025, it sold $23.1 billion, 52% more than the year before.", "It kept about $18 of every $100 it sold as profit.",
                              "In the newest quarter, to September 2026, sales were 65% higher than a year earlier."]
    assert found["years"][-1]["filed"] == "2026-02-11" and found["quarter"]["url"].endswith("/820313/000110465926013549/0001104659-26-013549-index.htm")
    assert figures.save("C1", None, 99) is None and figures.load("C1") is None


def test_figures_in_another_currency_and_losses():
    facts = {"facts": {"ifrs-full": {"Revenue": {"units": {"TWD": [fact("2025-01-01", "2025-12-31", 2e12, "2026-04-01", "20-F")]}},
                                     "ProfitLoss": {"units": {"TWD": [fact("2025-01-01", "2025-12-31", -1e11, "2026-04-01", "20-F")]}}}}}
    found = figures.summarise(facts)
    assert figures.in_words(found) == ["In the year to December 2025, it sold 2,000 billion TWD.", "It made a loss of about 5 of every 100 it sold."]
    assert figures.summarise({"facts": {}}) is None


def test_the_bigger_model_is_used_when_you_have_it(monkeypatch):
    monkeypatch.setattr(explain, "AI_MODEL", "")
    for have, expected in ((["qwen3.5:4b", "qwen3.5:9b"], "qwen3.5:9b"), (["qwen3.5:4b"], "qwen3.5:4b"), ([], "qwen3.5:4b")):
        monkeypatch.setattr(explain.httpx, "get", lambda *a, **k: httpx.Response(200, json={"models": [{"name": n} for n in have]}))
        assert explain.model() == expected
