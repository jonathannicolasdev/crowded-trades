"""Tests for the past test: nothing from the future, fair pairs and an honest answer."""
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import backtest  # noqa: E402

D = [date(2026, 1, 1) + timedelta(n) for n in range(30)]


def test_drops_run_from_the_high_to_the_low():
    levels = [100, 110, 104, 100, 103, 99, 105, 111, 120, 113]
    assert backtest.market_drops(list(zip(D, levels))) == [(D[1], D[5]), (D[8], D[9])]  # the last one isn't over yet
    assert backtest.market_drops(list(zip(D, [100, 97, 101, 98]))) == []


def stock(cusip, beta=1.0, industry="XLK", score=None, funds=5, **more):
    return {"cusip": cusip, "beta": beta, "industry": industry, "traded": 1e7, "wobble": 0.02, "run": 0.0, "score": score, "funds": funds, **more}


def test_pairs_are_close_in_the_same_industry_and_not_the_same_company():
    others = [stock(f"{i:06d}100", 1 + i / 50) for i in range(1, 40)] + [stock("AAAAAA200"), stock("ZZZZZZ100", industry="XLE")]
    (crowded, found), = backtest.pair([stock("AAAAAA100")], others)
    assert [o["cusip"] for o in found] == ["000001100", "000002100", "000003100"]
    assert backtest.pair([stock("AAAAAA100", beta=9)], others) == []  # nothing is similar, so it isn't forced
    assert backtest.lean(crowded, found) == pytest.approx(-0.04)


def test_the_middle_of_the_ranking_is_left_out():
    stocks = [stock(f"{i:03d}", score=1 - i / 20) for i in range(20)] + [stock("few", funds=1)]
    crowded, others = backtest.groups(stocks, "main")
    assert [s["cusip"] for s in crowded] == ["000", "001"]
    assert [s["cusip"] for s in others] == [f"{i:03d}" for i in range(10, 20)] + ["few"]


@pytest.mark.parametrize("low, high, gaps, expected", [
    (-.3, -.1, [-1, -1, 1], "yes"), (-.3, -.1, [1, 1, -1], "mixed"), (-.3, .1, [-1, -1], "unclear"), (.1, .3, [1, 1], "opposite"), (None, None, [], "not enough")])
def test_the_answer_follows_the_rule(low, high, gaps, expected):
    assert backtest.verdict({"low": low, "high": high}, [{"gap": g} for g in gaps]) == expected


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two quarters, two funds and five months of prices. One fund corrects its report later, and one stock splits."""
    days = [d for d in (date(2026, 1, 5) + timedelta(n) for n in range(180)) if d.weekday() < 5]
    with duckdb.connect(str(tmp_path / "c.duckdb")) as db:
        db.execute("""CREATE TABLE funds AS SELECT * FROM (VALUES ('1', 'F1', 'stock picker'), ('2', 'F2', 'stock picker')) t(cik, fund, style);
            CREATE TABLE filings (accession VARCHAR, cik VARCHAR, period DATE, filing_date DATE, has_holdings BOOLEAN, is_amendment BOOLEAN, amendment_no INTEGER, role VARCHAR);
            CREATE TABLE positions (accession VARCHAR, cusip VARCHAR, issuer VARCHAR, title VARCHAR, kind VARCHAR, amount BIGINT, value_usd BIGINT);
            INSERT INTO filings VALUES ('a', '1', '2025-12-31', '2026-02-10', true, false, NULL, 'original'), ('b', '2', '2025-12-31', '2026-02-12', true, false, NULL, 'original'),
                ('c', '1', '2026-03-31', '2026-05-10', true, false, NULL, 'original'), ('d', '2', '2026-03-31', '2026-05-15', true, false, NULL, 'original'),
                ('e', '1', '2026-03-31', '2026-05-18', true, true, 1, 'new holdings');
            INSERT INTO positions SELECT f, 'AAAAAA100', 'ALPHA', 'COM', 'SHARES', 100, 1000 FROM (VALUES ('a'), ('b'), ('c'), ('d')) t(f);
            INSERT INTO positions VALUES ('e', 'BBBBBB100', 'BETA', 'COM', 'SHARES', 100, 1000)""")
        db.execute((Path(backtest.ROOT) / "rules.sql").read_text())
    with duckdb.connect(str(tmp_path / "p.duckdb")) as db:
        db.execute("CREATE TABLE prices (day DATE, key VARCHAR, shares DOUBLE, close DOUBLE); CREATE TABLE splits (key VARCHAR, day DATE, old DOUBLE, new DOUBLE)")
        split = date(2026, 5, 4)
        rows = []
        for i, d in enumerate(days):
            up = 100 * (1.01 if i % 2 else 1) * (1.002 ** (i % 7))
            rows += [(d, "SPY", 1e7, up), (d, "XLK", 1e7, up), (d, "BBB", 1e6, up), (d, "AAA", 1e6 * (10 if d >= split else 1), up * 10 / (10 if d >= split else 1))]
        db.executemany("INSERT INTO prices VALUES (?, ?, ?, ?)", rows)
        db.execute("INSERT INTO splits VALUES ('AAA', ?, 1, 10)", [split])
        db.execute("""CREATE TABLE changes AS SELECT key, day, 1 AS n, close * CASE WHEN key = 'AAA' AND day = DATE '2026-05-04' THEN 10 ELSE 1 END
            / lag(close) OVER (PARTITION BY key ORDER BY day) - 1 AS change FROM prices QUALIFY change IS NOT NULL""")
    monkeypatch.setattr(backtest, "DB", tmp_path / "c.duckdb")
    monkeypatch.setattr(backtest, "PRICES_DB", tmp_path / "p.duckdb")
    monkeypatch.setattr(backtest, "MIN_FUNDS", 1)
    db = backtest.connect()
    db.execute("INSERT INTO market.names VALUES ('2026-01-05', 'AAAAAA100', 'AAA', 'AAA'), ('2026-01-05', 'BBBBBB100', 'BBB', 'BBB'), ('2026-06-20', 'AAAAAA100', 'NEW', 'NEW')")
    yield db
    db.close()


def test_rankings_wait_for_the_filings_and_ignore_what_came_later(world):
    (quarter, before, day), = backtest.ranking_days(world)
    assert (quarter, before, day) == (date(2026, 3, 31), date(2025, 12, 31), date(2026, 5, 18))
    now = backtest.snapshot(world, quarter, before, day)
    assert [(s["ticker"], s["funds"]) for s in now] == [("AAA", 2)]  # filed the same day is too late, and so is the new ticker
    later = backtest.snapshot(world, quarter, before, date(2026, 5, 20))
    assert {s["ticker"] for s in later} == {"AAA", "BBB"}


def test_a_split_after_the_quarter_changes_neither_days_to_sell_nor_returns(world):
    stock, = backtest.snapshot(world, date(2026, 3, 31), date(2025, 12, 31), date(2026, 5, 18))
    assert stock["days_to_sell"] == pytest.approx(200 / (1e6 * 0.2))  # filings count old shares, so volume must too
    change = backtest.falls(world, {"AAA", "BBB"}, date(2026, 4, 30), date(2026, 5, 29))
    assert change["AAA"] == pytest.approx(change["BBB"])


def test_what_is_missing_comes_with_a_command(world, monkeypatch, tmp_path):
    monkeypatch.setattr(backtest, "MARKET_DB", tmp_path / "p.duckdb")
    assert backtest.missing() == [
        "Older filings are missing (2025-09-30). Run: python download.py --sets 3 and then: python build.py"]


def test_one_stock_is_shown_as_it_was_then(monkeypatch, world):
    stocks = [stock(f"{i:06d}100", score=1 - i / 20, key=f"K{i}", ticker=f"K{i}", issuer="X") for i in range(20)]
    start, end = date(2026, 5, 4), date(2026, 5, 29)
    monkeypatch.setattr(backtest, "falls", lambda db, keys, a, b: {k: -0.3 if k == "K0" else -0.1 for k in keys})
    found = backtest.one_by_one(world, [(None, None, date(2026, 5, 1))], [stocks], [(start, end)], {start: -0.02}, {start: 1.0, end: 0.9})
    first, = found["K0"]["drops"]
    assert (first["crowded"], first["place"], first["of"], first["funds"]) == (True, 1, 20, 5)
    assert first["stock"] == -0.3 and first["similar"] == pytest.approx(-0.1) and first["market"] == pytest.approx(-0.1)
    last, = found["K19"]["drops"]
    assert not last["crowded"] and "K19" not in last["twins"]  # never compared with itself
