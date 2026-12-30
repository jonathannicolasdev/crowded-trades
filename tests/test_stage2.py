"""Tests for tickers, volume and the crowding rules, with made-up numbers. Run: python -m pytest"""
import sys
import zipfile
from datetime import date
from pathlib import Path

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
    days = [f"202609{d:02d}" for d in range(1, 21)]
    market.save(Q, [(d, t, k, ex) for d in days for t, k, ex, _ in volume],
                [(d, t, off) for d in days for t, _, _, off in volume],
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
              volume=[("AAA", "Stock", 30, 20), ("BBB", "Stock", 700, 0)], tickers=[(A, "AAA", 10), (B, "BBB", 10)])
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
              volume=[("AAA", "Stock", 10, 10)], tickers=[(A, "AAA", 10)])
    assert crowd(db)["AAA"]["funds"] == 2
    assert crowd(db, focused=True)["AAA"]["funds"] == 1


def test_a_fund_without_an_earlier_report_is_not_called_a_new_buyer(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch, now={1: [(A, "COM", 100, 10)], 2: [(A, "COM", 100, 10)]}, before={1: [(A, "COM", 100, 10)]},
              volume=[("AAA", "Stock", 10, 10)], tickers=[(A, "AAA", 10)])
    a = crowd(db)["AAA"]
    assert (a["funds"], a["funds_change"], a["shares_change"]) == (2, 0, 0)
    assert crowd(db, before=date.min)["AAA"]["funds_change"] is None


def test_warrants_etfs_and_preferred_stay_out(tmp_path, monkeypatch):
    titles = {"1": "*W EXP 12/1/202", "2": "W EXP 12/1/202", "3": "SEMICONDUCTR ETF", "4": "PFD SER A", "5": "COM",
              "6": "SPON ADR REP PFD", "7": "COM UT LTD PTN", "8": "CL A", "9": "ORD SHS NEW"}
    rows = [(f"00000000{n}", t, 100, 10) for n, t in titles.items()]
    db = make(tmp_path, monkeypatch, now={1: rows}, before={}, volume=[("T5", "ETF", 10, 10), ("T8", "Stock", 10, 10)],
              tickers=[("000000005", "T5", 10), ("000000008", "T8", 10)])
    got = dict(db.execute("SELECT cusip[9:], type FROM securities(?, DATE '9999-12-31')", [Q]).fetchall())
    assert got == {"1": "WARRANT", "2": "WARRANT", "3": "ETF", "4": "PREFERRED", "5": "ETF",
                   "6": "STOCK", "7": "STOCK", "8": "STOCK", "9": "STOCK"}


def test_no_volume_means_not_ranked_but_not_hidden(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch, now={1: [(A, "COM", 100, 10), (B, "COM", 100, 10)]}, before={},
              volume=[("AAA", "Stock", 10, 10)], tickers=[(A, "AAA", 10), (B, "BBB", 10)])
    got = crowd(db)
    assert got["AAA"]["place"] == 1
    assert got["BBB"]["place"] is None and got["BBB"]["days_to_sell"] is None


def test_split_is_flagged_and_real_buying_is_not(tmp_path, monkeypatch):
    db = make(tmp_path, monkeypatch, now={1: [(A, "COM", 1000, 100), (B, "COM", 1000, 100)]},
              before={1: [(A, "COM", 1000, 10), (B, "COM", 100, 10)]},
              volume=[("AAA", "Stock", 10, 10), ("BBB", "Stock", 10, 10)], tickers=[(A, "AAA", 10), (B, "BBB", 10)])
    got = crowd(db)
    assert got["AAA"]["maybe_split"] and not got["BBB"]["maybe_split"]


def test_three_spellings_of_one_ticker():
    assert market.key("BRK.B") == market.key("BRK/B") == market.key("BRKB") == "BRKB"
    assert market.key("BACpK") == ""  # preferred shares are left alone


def test_reading_the_three_kinds_of_file(tmp_path):
    midas = tmp_path / "individual_security_2026_q3.zip"
    header = "Date,Security,Ticker,LitVol('000),OrderVol('000),HiddenVol('000)\n"
    lines = "".join(f"2026{m:02d}{d:02d}.0,Stock,BRK.B,1.5,99,0.5\n" for m in (8, 9) for d in range(1, 29))
    with zipfile.ZipFile(midas, "w") as z:
        z.writestr("README.txt", "x" * 9999)
        z.writestr("q3_2026_all.csv", header + lines + "20261001,Stock,BRK.B,9,9,9\n")
    rows = market.read_midas(midas, Q)
    assert len(rows) == 20 and rows[-1] == ("20260928", "BRK.B", "STOCK", 2000)

    finra = tmp_path / "CNMSshvol20260930.txt"
    finra.write_text("Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\r\n20260930|BRK/B|1|0|2.5|B,Q,N\r\n1\r\n")
    assert market.read_finra(finra) == [("20260930", "BRK/B", 2.5)]

    fails = tmp_path / "cnsfails202609b.zip"
    with zipfile.ZipFile(fails, "w") as z:
        z.writestr("cnsfails202609b.txt", "SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE\r\n"
                   "20260930|084670702|BRKB|5|BERKSHIRE \"B\" CL|.|\r\n".replace("|.|", "|.")
                   + "20260930|49177J102|KVUE|5|KENVUE|19.11\r\nTrailer record count 2\r\n")
    assert market.read_fails(fails) == [("20260930", "084670702", "BRKB", 'BERKSHIRE "B" CL', ""),
                                        ("20260930", "49177J102", "KVUE", "KENVUE", "19.11")]


def test_loading_a_quarter_twice_does_not_double_it(tmp_path):
    path = tmp_path / "m.duckdb"
    for _ in range(2):
        market.save(Q, [("20260930", "AAA", "STOCK", 1)], [], [("20260930", A, "AAA", "x", 1)], path)
    with duckdb.connect(str(path)) as db:
        assert db.execute("SELECT count(*) FROM volume").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM tickers").fetchone() == (1,)
