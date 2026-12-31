"""Tests for tickers, volume and the crowding rules, with made-up numbers. Run: python -m pytest"""
import sys
import zipfile
from datetime import date
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import market  # noqa: E402
from common import ROOT  # noqa: E402
import duckdb  # noqa: E402
import test_stage1 as one  # noqa: E402

Q, BEFORE = date(2026, 9, 30), date(2026, 6, 30)
FUNDS = [{"cik": str(c), "fund": f"Fund {c}", "style": s} for c, s in
         [(1, "stock picker"), (2, "stock picker"), (3, "activist"), (4, "quant")]]


def make(tmp_path, monkeypatch, now, before, volume, tickers, funds=FUNDS):
    """now/before: {fund: [(cusip, title, value, shares), ...]}"""
    filings = []
    for period, filed, book in (("30-SEP-2026", "13-NOV-2026", now), ("30-JUN-2026", "14-AUG-2026", before)):
        for cik, rows in book.items():
            rows = [["ACME", t, c, str(v), str(n), "SH", ""] for c, t, v, n in rows]
            filings.append(one.filing(len(filings) + 1, filed, rows, period=period, cik=str(cik)))
    monkeypatch.setattr(one, "FUND", funds)
    db = one.database(tmp_path, filings)
    path = tmp_path / "market.duckdb"
    days = [f"2026-09-{d:02d}" for d in range(1, 21)]
    market.save(Q, [(d, t, n, 10) for d in days for t, _, n in volume], [(t, k) for t, k, _ in volume],
                [("20260929", c, t, "ACME", p) for c, t, p in tickers], path)
    db.execute(f"ATTACH '{path}' AS market (READ_ONLY)")
    db.execute((ROOT / "crowding.sql").read_text())
    return db


def crowd(db, focused=False, pace=0.2, min_funds=1, columns="*", before=BEFORE):
    rows = db.execute(f"SELECT {columns} FROM crowding(?, ?, DATE '9999-12-31', ?, ?, ?) ORDER BY place, cusip",
                      [Q, before, focused, pace, min_funds])
    names = [d[0] for d in rows.description]
    return {r[names.index("ticker")]: dict(zip(names, r)) for r in rows.fetchall()}


A, B = "00000000A", "00000000B"


def test_days_to_sell_weights_and_change(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch,
              now={1: [(A, "COM", 600, 60), (B, "COM", 400, 40)], 2: [(A, "COM", 200, 20)], 3: [(A, "COM", 100, 10), (B, "COM", 300, 30)]},
              before={1: [(A, "COM", 300, 30), (B, "COM", 400, 40)], 2: [(B, "COM", 200, 20)], 3: [(B, "COM", 300, 30)]},
              volume=[("AAA", "CS", 50), ("BBB", "CS", 700)], tickers=[(A, "AAA", 10), (B, "BBB", 10)])
    got = crowd(db)
    a, b = got["AAA"], got["BBB"]
    assert (a["funds"], a["funds_change"], a["shares"]) == (3, 2, 90)
    assert a["days_to_sell"] == pytest.approx(90 / (50 * 0.2))
    assert a["avg_weight"] == pytest.approx((0.6 + 1 + 0.25) / 3)
    assert a["shares_change"] == pytest.approx(2)
    assert (b["funds"], b["funds_change"]) == (2, -1)
    assert (a["place"], b["place"]) == (1, 2)
    assert crowd(db, pace=0.1)["AAA"]["days_to_sell"] == pytest.approx(18)


def test_focused_ranking_leaves_out_quants(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch, now={1: [(A, "COM", 100, 10)], 4: [(A, "COM", 100, 10)]}, before={1: [(A, "COM", 100, 10)]},
              volume=[("AAA", "CS", 20)], tickers=[(A, "AAA", 10)])
    assert crowd(db)["AAA"]["funds"] == 2
    assert crowd(db, focused=True)["AAA"]["funds"] == 1


def test_a_fund_without_an_earlier_report_is_not_called_a_new_buyer(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch, now={1: [(A, "COM", 100, 10)], 2: [(A, "COM", 100, 10)]}, before={1: [(A, "COM", 100, 10)]},
              volume=[("AAA", "CS", 20)], tickers=[(A, "AAA", 10)])
    a = crowd(db)["AAA"]
    assert (a["funds"], a["funds_change"], a["shares_change"]) == (2, 0, 0)
    assert crowd(db, before=date.min)["AAA"]["funds_change"] is None


def test_types_come_from_massive_first_and_the_filing_second(tmp_path, monkeypatch):
    titles = {"1": "*W EXP 12/1/202", "2": "W EXP 12/1/202", "3": "SEMICONDUCTR ETF", "4": "PFD SER A", "5": "COM",
              "6": "SPON ADR REP PFD", "7": "COM UT LTD PTN", "8": "CL A", "9": "ORD SHS NEW"}
    rows = [(f"00000000{n}", t, 100, 10) for n, t in titles.items()]
    db = make(tmp_path, monkeypatch, now={1: rows}, before={}, volume=[("T5", "ETF", 20), ("T8", "ADRC", 20), ("T7", "UNIT", 20), ("T4", "CS", 20)],
              tickers=[(f"00000000{n}", f"T{n}", 10) for n in (4, 5, 7, 8)])
    got = dict(db.execute("SELECT cusip[9:], type FROM securities(?, DATE '9999-12-31')", [Q]).fetchall())
    assert got == {"1": "WARRANT", "2": "WARRANT", "3": "ETF", "4": "STOCK", "5": "ETF",
                   "6": "STOCK", "7": "STOCK", "8": "STOCK", "9": "STOCK"}


def test_no_volume_means_not_ranked_but_not_hidden(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch, now={1: [(A, "COM", 100, 10), (B, "COM", 100, 10)]}, before={},
              volume=[("AAA", "CS", 20)], tickers=[(A, "AAA", 10), (B, "BBB", 10)])
    got = crowd(db)
    assert got["AAA"]["place"] == 1
    assert got["BBB"]["place"] is None and got["BBB"]["days_to_sell"] is None


def test_split_is_flagged_and_real_buying_is_not(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch, now={1: [(A, "COM", 1000, 100), (B, "COM", 1000, 100)]},
              before={1: [(A, "COM", 1000, 10), (B, "COM", 100, 10)]},
              volume=[("AAA", "CS", 20), ("BBB", "CS", 20)], tickers=[(A, "AAA", 10), (B, "BBB", 10)])
    got = crowd(db)
    assert got["AAA"]["maybe_split"] and not got["BBB"]["maybe_split"]


def test_two_spellings_of_one_ticker():
    assert market.key("BRK.B") == market.key("BRKB") == "BRKB"
    assert market.key("BACpK") == ""  # preferred shares are left alone


def test_reading_the_ticker_file(tmp_path):
    fails = tmp_path / "cnsfails202609b.zip"
    with zipfile.ZipFile(fails, "w") as z:
        z.writestr("cnsfails202609b.txt", "SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE\r\n"
                   "20260930|084670702|BRKB|5|BERKSHIRE \"B\" CL|.|\r\n".replace("|.|", "|.")
                   + "20260930|49177J102|KVUE|5|KENVUE|19.11\r\nTrailer record count 2\r\n")
    assert market.read_fails(fails) == [("20260930", "084670702", "BRKB", 'BERKSHIRE "B" CL', ""),
                                        ("20260930", "49177J102", "KVUE", "KENVUE", "19.11")]


def test_loading_a_quarter_twice_does_not_double_it_and_drops_the_old_volume(tmp_path):
    path = tmp_path / "m.duckdb"
    with duckdb.connect(str(path)) as db:
        db.execute("CREATE TABLE volume (quarter DATE)")
    for _ in range(2):
        market.save(Q, [("2026-09-30", "AAA", 1, 1)], [("AAA", "CS")], [("20260930", A, "AAA", "x", 1)], path)
    with duckdb.connect(str(path)) as db:
        assert {t for t, in db.execute("SELECT table_name FROM duckdb_tables()").fetchall()} == {"daily_volume", "types", "tickers"}
        for table in ("daily_volume", "types", "tickers"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)


def test_quiet_days_count_as_zero_but_days_before_a_listing_do_not(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch, now={1: [(A, "COM", 100, 10), (B, "COM", 100, 10)]}, before={},
              volume=[], tickers=[(A, "QUIET", 10), (B, "NEW", 10)])
    db.execute("DETACH market")
    days = [f"2026-09-{d:02d}" for d in range(1, 21)]
    market.save(Q, [(d, "OTHER", 1, 1) for d in days] + [(days[0], "QUIET", 100, 1), (days[9], "QUIET", 100, 1)]
                + [(d, "NEW", 100, 1) for d in days[10:]], [], [("20260929", A, "QUIET", "x", 1), ("20260929", B, "NEW", "x", 1)],
                tmp_path / "market.duckdb")
    db.execute(f"ATTACH '{tmp_path / 'market.duckdb'}' AS market (READ_ONLY)")
    got = dict(db.execute("SELECT ticker, adv FROM securities(?, DATE '9999-12-31')", [Q]).fetchall())
    assert got == {"QUIET": 10, "NEW": 100}


def test_split_days_are_counted_in_new_shares():
    rows = [("2026-09-10", "AAA", 100, 40.0), ("2026-09-11", "AAA", 400, 10.0), ("2026-09-10", "BBB", 5, 1.0)]
    splits = [["AAA", "2026-09-11", 1, 4], ["BBB", "2026-10-02", 1, 2]]  # BBB split after the quarter: ignored
    assert market.adjust_for_splits(rows, splits, Q) == [
        ("2026-09-10", "AAA", 400, 10.0), ("2026-09-11", "AAA", 400, 10.0), ("2026-09-10", "BBB", 5, 1.0)]


def fake(answer):
    return market.Massive("SECRET", httpx.Client(transport=httpx.MockTransport(answer)), seconds=0)


def test_volume_skips_weekends_and_holidays_and_is_not_split_adjusted(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "FILES", tmp_path)
    asked = []

    def answer(request):
        asked.append(request)
        day = request.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json={"resultsCount": 0} if day == "2026-09-07" else {"results": [{"T": "BRK.B", "v": 5, "c": 2.5}]})

    rows = market.get_volume(fake(answer), Q)
    assert len(rows) == 20 and rows[0] == ("2026-09-30", "BRK.B", 5, 2.5) and rows[-1][0] == "2026-09-02"
    assert all(r.url.params["adjusted"] == "false" and "SECRET" not in str(r.url) for r in asked)
    assert asked[0].headers["authorization"] == "Bearer SECRET"
    assert "SECRET" not in "".join(f.read_text() for f in tmp_path.iterdir())
    market.get_volume(fake(lambda r: httpx.Response(500)), Q)  # a second run uses the saved files


def test_pages_are_followed_but_the_key_never_leaves_massive():
    def answer(request):
        if "cursor" in str(request.url):
            return httpx.Response(200, json={"results": [2]})
        return httpx.Response(200, json={"results": [1], "next_url": "https://api.massive.com/v3/x?cursor=2"})

    assert fake(answer).all_pages("/v3/x", {}) == [1, 2]
    with pytest.raises(SystemExit):
        fake(lambda r: httpx.Response(200, json={"next_url": "https://evil.example/x"})).all_pages("/v3/x", {})


def test_slow_down_and_bad_key():
    answers = [httpx.Response(429), httpx.Response(200, json={"results": []})]
    assert fake(lambda r: answers.pop(0)).get("https://api.massive.com/x") == {"results": []}
    with pytest.raises(SystemExit, match="didn't accept that key"):
        fake(lambda r: httpx.Response(401)).get("https://api.massive.com/x")
