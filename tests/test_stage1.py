"""Tests with small made-up data sets, in the SEC's file format. Run: python -m pytest"""
import sys
import zipfile
from datetime import date
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from build import build  # noqa: E402
from download import find_sets  # noqa: E402

SUB = "ACCESSION_NUMBER FILING_DATE SUBMISSIONTYPE CIK PERIODOFREPORT".split()
COVER = "ACCESSION_NUMBER REPORTCALENDARORQUARTER ISAMENDMENT AMENDMENTNO AMENDMENTTYPE FILINGMANAGER_NAME REPORTTYPE ADDITIONALINFORMATION".split()
SUMMARY = "ACCESSION_NUMBER TABLEENTRYTOTAL TABLEVALUETOTAL ISCONFIDENTIALOMITTED".split()
INFO = "ACCESSION_NUMBER INFOTABLE_SK NAMEOFISSUER TITLEOFCLASS CUSIP VALUE SSHPRNAMT SSHPRNAMTTYPE PUTCALL".split()
FUND = [{"cik": "111", "fund": "Test Fund", "style": "stock picker"}]


def filing(number, filed, rows, form="13F-HR", kind="", no="", period="30-JUN-2026", cik="0000000111", note=""):
    return dict(acc=f"0000000001-26-{number:06d}", filed=filed, rows=rows, form=form, kind=kind,
                no=no, period=period, cik=cik, note=note)


def row(cusip, value, shares, unit="SH", putcall="", name="ACME \"A\" INC"):
    return [name, "COM", cusip, str(value), str(shares), unit, putcall]


def database(tmp_path, *sets):
    zips = []
    for i, filings in enumerate(sets):
        tables = {"SUBMISSION": [SUB], "COVERPAGE": [COVER], "SUMMARYPAGE": [SUMMARY], "INFOTABLE": [INFO]}
        for f in filings:
            tables["SUBMISSION"].append([f["acc"], f["filed"], f["form"], f["cik"], f["period"]])
            tables["COVERPAGE"].append([f["acc"], f["period"], "Y" if f["no"] else "N", f["no"], f["kind"],
                                        "TEST FUND LP", "13F HOLDINGS REPORT", f["note"]])
            tables["SUMMARYPAGE"].append([f["acc"], str(len(f["rows"])), str(sum(int(r[3]) for r in f["rows"])), "N"])
            tables["INFOTABLE"] += [[f["acc"], str(n), *r] for n, r in enumerate(f["rows"], 1)]
        zips.append(tmp_path / f"{i}_form13f.zip")
        with zipfile.ZipFile(zips[-1], "w") as z:
            for name, lines in tables.items():
                z.writestr(f"folder/{name}.tsv", "\r\n".join("\t".join(line) for line in lines) + "\r\n")
    build(zips, FUND, tmp_path / "test.duckdb")
    return duckdb.connect(str(tmp_path / "test.duckdb"))


def held(db, as_of="9999-12-31"):
    return dict(db.execute("SELECT ltrim(cusip, '0') || ' ' || kind, amount FROM holdings_as_of(?::DATE)", [as_of]).fetchall())


def test_new_holdings_are_added_and_only_from_their_filing_date(tmp_path):
    db = database(tmp_path,
                  [filing(1, "14-AUG-2026", [row("AAA", 100, 10)])],
                  [filing(2, "16-NOV-2026", [row("BBB", 50, 5)], "13F-HR/A", "NEW HOLDINGS", "1")])
    assert held(db) == {"AAA SHARES": 10, "BBB SHARES": 5}
    assert held(db, "2026-11-15") == {"AAA SHARES": 10}
    assert held(db, "2026-08-13") == {}
    assert db.execute("SELECT last_filed FROM holdings WHERE cusip = '000000BBB'").fetchone() == (date(2026, 11, 16),)


def test_restatement_replaces_everything_before_it(tmp_path):
    db = database(tmp_path, [
        filing(1, "14-AUG-2026", [row("AAA", 100, 10)]),
        filing(2, "20-AUG-2026", [row("BBB", 50, 5)], "13F-HR/A", "NEW HOLDINGS", "1"),
        filing(3, "25-AUG-2026", [row("AAA", 90, 9)], "13F-HR/A", "RESTATEMENT", "2"),
        filing(4, "30-AUG-2026", [row("CCC", 70, 7)], "13F-HR/A", "NEW HOLDINGS", "3")])
    assert held(db) == {"AAA SHARES": 9, "CCC SHARES": 7}
    assert held(db, "2026-08-21") == {"AAA SHARES": 10, "BBB SHARES": 5}


def test_restatement_on_the_same_day_still_wins(tmp_path):
    db = database(tmp_path, [
        filing(9, "14-AUG-2026", [row("AAA", 100, 10)]),
        filing(2, "14-AUG-2026", [row("AAA", 90, 9)], "13F-HR/A", "RESTATEMENT", "1")])
    assert held(db) == {"AAA SHARES": 9}


def test_amendment_without_its_original_is_not_shown_as_the_whole_portfolio(tmp_path):
    db = database(tmp_path, [filing(2, "16-NOV-2026", [row("BBB", 50, 5)], "13F-HR/A", "NEW HOLDINGS", "1")])
    assert held(db) == {}
    assert db.execute("SELECT status FROM filing_status").fetchone() == ("ignored: original not loaded",)


def test_amendment_with_no_type_is_not_guessed(tmp_path):
    db = database(tmp_path, [filing(1, "14-AUG-2026", [row("AAA", 100, 10)]),
                             filing(2, "20-AUG-2026", [row("AAA", 90, 9)], "13F-HR/A", "", "1")])
    assert held(db) == {"AAA SHARES": 10}


def test_options_and_debt_are_never_mixed_with_shares(tmp_path):
    db = database(tmp_path, [filing(1, "14-AUG-2026", [
        row("AAA", 100, 10), row("AAA", 50, 5), row("AAA", 900, 90, putcall="Put"),
        row("AAA", 800, 80, putcall="Call"), row("AAA", 700, 70, unit="PRN")])])
    assert held(db) == {"AAA SHARES": 15, "AAA PUT": 90, "AAA CALL": 80, "AAA DEBT": 70}
    assert db.execute("SELECT amount FROM share_holdings").fetchall() == [(15,)]
    assert db.execute("SELECT sum(amount) FROM option_holdings").fetchone() == (170,)


def test_old_values_in_thousands_become_dollars(tmp_path):
    db = database(tmp_path, [
        filing(1, "14-NOV-2022", [row("AAA", 100, 10)], period="30-SEP-2022"),
        filing(2, "14-FEB-2023", [row("AAA", 100_000, 10)], period="31-DEC-2022"),
        # An old quarter amended after the change is already in dollars.
        filing(3, "15-FEB-2023", [row("BBB", 100_000, 10)], "13F-HR/A", "NEW HOLDINGS", "1", period="30-SEP-2022")])
    assert {v for v, in db.execute("SELECT value_usd FROM holdings").fetchall()} == {100_000}


def test_a_filing_in_two_data_sets_counts_once_and_other_funds_are_left_out(tmp_path):
    ours = filing(1, "14-AUG-2026", [row("AAA", 100, 10), row("AAA", 100, 10)])
    other = filing(2, "14-AUG-2026", [row("ZZZ", 1, 1)], cik="0000000222")
    assert held(database(tmp_path, [ours, other], [ours])) == {"AAA SHARES": 20}


def test_cover_page_text_with_a_line_break_still_loads(tmp_path):
    db = database(tmp_path, [filing(1, "14-AUG-2026", [row("AAA", 100, 10)], note="first line\r\nsecond line")])
    assert held(db) == {"AAA SHARES": 10}


def test_a_damaged_holdings_row_stops_the_build(tmp_path):
    with pytest.raises(SystemExit):
        database(tmp_path, [filing(1, "14-AUG-2026", [row("AAA", 100, 10, name="BAD\tNAME")])])


def test_newest_data_sets_come_first():
    html = ('<a href="/files/x/2023q4_form13f.zip"> <a href="/files/y/01sep2026-30nov2026_form13f.zip">'
            '<a href="/files/x/01dec2025-28feb2026_form13f.zip"> <a href="/readme.pdf">')
    assert [s.rsplit("/", 1)[1] for s in find_sets(html)] == [
        "01sep2026-30nov2026_form13f.zip", "01dec2025-28feb2026_form13f.zip", "2023q4_form13f.zip"]
