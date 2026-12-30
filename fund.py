"""Look at one fund.

    python fund.py farallon
    python fund.py farallon --quarter 2026-06-30
    python fund.py farallon --quarter 2026-06-30 --as-of 2026-09-01    only what was public that day
"""
import argparse
import sys
from datetime import date

from common import NOTICE, open_db, print_table


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("name", help="part of the fund's name in funds.csv")
    parser.add_argument("--quarter", type=date.fromisoformat, help="quarter end, like 2026-09-30")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.max, help="use only filings public by this day")
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()

    db = open_db()
    matches = db.execute("SELECT cik, fund FROM funds WHERE contains(lower(fund), lower(?))", [args.name]).fetchall()
    if len(matches) != 1:
        names = matches or db.execute("SELECT cik, fund FROM funds ORDER BY fund").fetchall()
        sys.exit("Pick one fund: " + ", ".join(row[1] for row in names))
    cik, fund = matches[0]
    quarters = [row[0] for row in db.execute(
        "SELECT DISTINCT period FROM holdings_as_of(?) WHERE cik = ? ORDER BY 1 DESC", [args.as_of, cik]).fetchall()]
    quarter = args.quarter or (quarters[0] if quarters else None)
    if quarter not in quarters:
        sys.exit(f"Nothing loaded for that. Quarters available for {fund}: {', '.join(map(str, quarters)) or 'none'}")

    known = "" if args.as_of == date.max else f", using only filings public by {args.as_of}"
    print(f"{fund}, holdings on {quarter}{known}\n")
    print_table(["Filed", "Type", "What we did", "Filing"], db.execute("""
        SELECT filing_date, role, status, accession FROM filings_as_of(?)
        WHERE cik = ? AND period = ? ORDER BY filing_date, is_amendment, amendment_no""",
        [args.as_of, cik, quarter]).fetchall())

    for title, kinds, unit in (("SHARES", ["SHARES"], "Shares"),
                               ("OPTIONS (kept apart from shares)", ["PUT", "CALL"], "Shares covered"),
                               ("CONVERTIBLE DEBT", ["DEBT"], "Face value $")):
        rows = db.execute("""
            SELECT issuer, title, cusip, kind, amount, value_usd, last_filed FROM holdings_as_of(?)
            WHERE cik = ? AND period = ? AND list_contains(?, kind) ORDER BY value_usd DESC, cusip""",
            [args.as_of, cik, quarter, kinds]).fetchall()
        if rows:
            print(f"\n{title}: top {min(args.top, len(rows))} of {len(rows)}\n")
            print_table(["Company", "Class", "CUSIP", "Kind", unit, "Value $", "Filed"], rows[:args.top])
    print(NOTICE)


if __name__ == "__main__":
    main()
