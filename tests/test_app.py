"""The web app must show the same numbers as the databases. Run: python -m pytest"""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import app as web  # noqa: E402
import test_stage2 as two  # noqa: E402

A, B = two.A, two.B


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = two.make(tmp_path, monkeypatch,
                  now={1: [(A, "COM", 600, 60), (B, "COM", 400, 40)], 2: [(A, "COM", 200, 20)], 3: [(A, "COM", 100, 10)]},
                  before={1: [(A, "COM", 300, 30)], 3: [(B, "COM", 300, 30)]},
                  volume=[("AAA", "CS", 50), ("BBB", "CS", 40)], tickers=[(A, "AAA", 10), (B, "BBB", 10)])
    monkeypatch.setattr(web, "open_all", lambda: db)
    monkeypatch.setattr(web, "MIN_FUNDS", 1)
    monkeypatch.setattr(web.prices, "PRICES_DB", tmp_path / "no-prices.duckdb")
    with TestClient(web.app) as client:
        yield client


def test_board(client):
    board = client.get("/api/board").json()
    stocks = {s["ticker"]: s for s in board["stocks"]}
    assert (board["quarter"], board["previous"], len(board["funds"])) == ("2026-09-30", "2026-06-30", 3)
    assert stocks["AAA"]["days_to_sell"] == pytest.approx(90 / (50 * 0.2)) and stocks["AAA"]["adv"] == 50
    assert (stocks["AAA"]["place"], stocks["BBB"]["place"], board["pace"], board["left_out"]) == (1, 2, 0.2, [])
    assert stocks["AAA"]["cells"]["Fund 1"] == [0.6, "held"]
    assert stocks["AAA"]["cells"]["Fund 2"] == [1, "unknown"]  # no earlier report, so not "new"
    assert stocks["AAA"]["cells"]["Fund 3"] == [1, "new"]
    assert stocks["BBB"]["cells"]["Fund 3"] == [None, "sold"]
    assert (stocks["AAA"]["joined"], stocks["BBB"]["left"]) == (1, 1)
    for s in stocks.values():
        assert s["funds_change"] == s["joined"] - s["left"]


def test_details_and_missing_pages(client):
    owners = {o["fund"]: o for o in client.get(f"/api/stocks/{A}").json()["owners"]}
    assert owners["Fund 1"]["shares"] == 60 and owners["Fund 1"]["cik"] == "1"
    assert owners["Fund 1"]["accessions"].startswith("0000000001-26-") and owners["Fund 1"]["last_filed"] == "2026-11-13"
    fund = client.get("/api/funds/Fund 1").json()
    assert [h["ticker"] for h in fund["holdings"]] == ["AAA", "BBB"] and fund["filings"][0]["status"] == "used"
    assert client.get("/api/stocks/NOPE").status_code == client.get("/api/funds/NOPE").status_code == 404
    assert "Crowded trades" in client.get("/").text


@pytest.fixture
def listed(client, tmp_path, monkeypatch):
    """The SEC's list of companies: one that the funds own and one that they don't."""
    path = tmp_path / "companies.json"
    path.write_text(json.dumps({"0": {"cik_str": 5, "ticker": "AAA", "title": "Alpha"}, "1": {"cik_str": 77, "ticker": "ZZ-B", "title": "Zeta Bolts Inc"}}))
    monkeypatch.setattr(web.library, "COMPANIES", path)
    web.data.pop("listed", None)
    yield
    web.data.pop("listed", None)


def test_why_streams_sections_and_explains_problems(client, monkeypatch):
    part = {"section": "funds", "title": "T", "sentences": [], "sources": [], "found": 0, "removed": {}}
    asked = []

    def explain(cusip, ticker, owners):
        asked.append((cusip, ticker, sorted(owners)))
        yield part

    monkeypatch.setattr(web.library, "documents", lambda **wanted: [{"document": "K1"}] if "cusip" in wanted else [])
    monkeypatch.setattr(web.explain, "explain", explain)
    web.answers.clear()
    for _ in range(2):
        assert [json.loads(line) for line in client.get("/api/why/AAA").text.splitlines()] == [part]
    assert asked == [(A, "AAA", ["Fund 1", "Fund 2", "Fund 3"])]  # the second time came from memory

    def broken(**wanted):
        raise web.library.LibraryError("Qdrant isn't running.")
    monkeypatch.setattr(web.library, "documents", broken)
    monkeypatch.setattr(web.library, "ready", broken)
    assert json.loads(client.get("/api/why/AAA").text) == {"problem": "Qdrant isn't running."}
    assert client.get("/api/library").json()["problem"] == "Qdrant isn't running."
    assert len(client.get("/api/company/AAA").json()["owners"]) == 3  # who owns it doesn't need Qdrant
    assert client.get("/api/why/NOPE").status_code == 404


def test_searching_any_company(client, listed):
    def found(q):
        return [(c["ticker"], c["funds"]) for c in client.get("/api/search", params={"q": q}).json()["found"]]
    assert found("aaa") == [("AAA", 3)] and found("bolts") == found("zz.b") == found("ZZB") == [("ZZ-B", 0)]
    assert found("") == found("nothing like it") == []


def test_documents_need_an_email_and_then_go_to_the_right_place(client, listed, monkeypatch):
    monkeypatch.setenv("SEC_EMAIL", "")
    asked = []
    monkeypatch.setattr(web.library, "documents", lambda **wanted: [dict(form="10-K", filed="2026-02-01", fund=None, url="u", document="K")])
    monkeypatch.setattr(web.library, "collect", lambda sec, cusip, ticker, owners: asked.append((cusip, ticker, owners)))
    assert client.post("/api/company/AAA/documents").json() == {"problem": "needs email"} and asked == []
    assert client.post("/api/email", json={"email": "not an email"}).status_code == 422
    assert client.post("/api/email", json={"email": "me@example.org"}).json() == {"problem": None}
    for ticker in ("AAA", "ZZB"):
        assert client.post(f"/api/company/{ticker}/documents").json() == {"problem": None}
    assert asked == [(A, "AAA", {"1": "Fund 1", "2": "Fund 2", "3": "Fund 3"}), (None, "ZZ-B", {})]
    company = client.get("/api/company/ZZ-B").json()
    assert (company["id"], company["owners"], company["place"]) == ("CIK77", [], None)


def test_the_browser_always_checks_for_a_newer_page(client):
    first = client.get("/")
    assert first.status_code == 200 and first.headers["cache-control"] == "no-cache"
    again = client.get("/", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"  # nothing new, so nothing is sent again
