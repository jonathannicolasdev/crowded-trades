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
        assert [json.loads(line) for line in client.get(f"/api/why/{A}").text.splitlines()] == [part]
    assert asked == [(A, "AAA", ["Fund 1", "Fund 2", "Fund 3"])]  # the second time came from memory

    def broken(**wanted):
        raise web.library.LibraryError("Qdrant isn't running.")
    monkeypatch.setattr(web.library, "documents", broken)
    monkeypatch.setattr(web.library, "ready", broken)
    assert json.loads(client.get(f"/api/why/{A}").text) == {"problem": "Qdrant isn't running."}
    assert client.get("/api/why").json()["problem"] == "Qdrant isn't running."
    assert client.get("/api/why/NOPE").status_code == 404
