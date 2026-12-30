"""Step 3: check the database before you trust it.

    python check.py
"""
from common import NOTICE, open_db, print_table

# Read by eye from the filings on sec.gov, not from this program.
KNOWN = [  # what, cik, period, public by, entries, total value
    ("Tiger Global, Q3 2026", "1167483", "2026-09-30", "9999-12-31", 45, 20_173_101_170),
    ("Farallon, Q2 2026, before its amendment", "909661", "2026-06-30", "2026-11-15", 89, 21_675_731_270),
    ("Farallon, Q2 2026, after its amendment", "909661", "2026-06-30", "2026-11-16", 92, 21_675_731_270 + 1_367_876_450),
]


def main() -> None:
    db = open_db()
    problems = []

    print("1. LATEST REPORT FROM EACH FUND (values in $ millions)\n")
    print_table(
        ["Fund", "Quarter end", "Filed", "Stocks", "Shares $m", "Calls $m", "Puts $m", "Debt $m", "Amendments"],
        db.execute("""
            WITH latest AS (SELECT cik, max(period) AS period FROM holdings GROUP BY cik),
            totals AS (
                SELECT cik, period, max(last_filed) AS filed,
                    count(*) FILTER (kind = 'SHARES') AS stocks,
                    round(coalesce(sum(value_usd) FILTER (kind = 'SHARES'), 0) / 1e6)::BIGINT AS shares,
                    round(coalesce(sum(value_usd) FILTER (kind = 'CALL'), 0) / 1e6)::BIGINT AS calls,
                    round(coalesce(sum(value_usd) FILTER (kind = 'PUT'), 0) / 1e6)::BIGINT AS puts,
                    round(coalesce(sum(value_usd) FILTER (kind = 'DEBT'), 0) / 1e6)::BIGINT AS debt
                FROM holdings JOIN latest USING (cik, period) GROUP BY cik, period)
            SELECT fund, period, filed, stocks, shares, calls, puts, debt,
                (SELECT count(*) FROM filing_status s WHERE s.cik = f.cik AND s.period = t.period
                 AND s.is_amendment AND s.status = 'used')
            FROM funds f LEFT JOIN totals t USING (cik) ORDER BY shares DESC NULLS LAST""").fetchall())
    missing = db.execute("SELECT fund FROM funds WHERE cik NOT IN (SELECT cik FROM holdings) ORDER BY 1").fetchall()
    if missing:
        problems.append("No holdings found for: " + ", ".join(row[0] for row in missing))
    newest = db.execute("SELECT max(period) FROM holdings").fetchone()[0]
    late = db.execute("SELECT fund FROM holdings GROUP BY fund HAVING max(period) < ? ORDER BY 1", [newest]).fetchall()
    if late:
        problems.append(f"No report for {newest} from: " + ", ".join(row[0] for row in late))

    print("\n\n2. IS EACH NAME THE FUND YOU MEANT?\n")
    print_table(["In funds.csv", "Name on its newest filing", "CIK"], db.execute("""
        SELECT fund, arg_max(name_as_filed, filing_date), funds.cik
        FROM funds JOIN filings USING (cik) GROUP BY ALL ORDER BY 1""").fetchall())

    print("\n\n3. AMENDED FILINGS\n")
    amended = db.execute("""
        SELECT fund, period, filing_date, role, s.status,
               (SELECT count(*) FROM positions p WHERE p.accession = s.accession), s.accession
        FROM filing_status s JOIN funds USING (cik)
        WHERE is_amendment OR status <> 'used' ORDER BY fund, period, filing_date""").fetchall()
    if amended:
        print_table(["Fund", "Quarter end", "Filed", "Type", "What we did", "Rows", "Filing"], amended)
    else:
        print("None.")
    for fund, period, _, role, _, _, accession in amended:
        if role == "unknown":
            problems.append(f"{fund} {period}: amendment {accession} doesn't say what type it is, so it was left out.")
    for fund, period, count, total in db.execute("""
        WITH full_reports AS (
            SELECT s.cik, s.period, p.* FROM filing_status s JOIN positions p USING (accession)
            WHERE status = 'used' AND role <> 'new holdings')
        SELECT fund, s.period, count(*) FILTER (EXISTS (
                   SELECT 1 FROM full_reports b WHERE b.cik = s.cik AND b.period = s.period
                   AND b.cusip = p.cusip AND b.kind = p.kind AND b.amount = p.amount)) AS same, count(*)
        FROM filing_status s JOIN positions p USING (accession) JOIN funds USING (cik)
        WHERE status = 'used' AND role = 'new holdings' GROUP BY ALL HAVING same > 0""").fetchall():
        problems.append(f"{fund} {period}: {count} of {total} 'new holdings' rows repeat the full report, "
                        "so they may be counted twice.")

    print("\n\n4. DO OUR ROWS ADD UP TO THE TOTALS THE FUNDS STATED?\n")
    checked, wrong = 0, []
    for row in db.execute("""
        SELECT fund, period, filing_date, accession, stated_rows, count(p.accession),
               stated_value, coalesce(sum(value_as_filed), 0)::BIGINT
        FROM filings f JOIN funds USING (cik) LEFT JOIN positions p USING (accession)
        WHERE has_holdings GROUP BY ALL ORDER BY fund, filing_date""").fetchall():
        checked += 1
        rows_differ = row[4] != row[5]
        value_differs = row[6] is None or abs(row[6] - row[7]) > max(row[5], 1)  # rounding: $1 a row
        if rows_differ or value_differs:
            wrong.append(row)
    print(f"{checked - len(wrong)} of {checked} filings match their own stated totals.")
    if wrong:
        print()
        print_table(["Fund", "Quarter end", "Filed", "Filing", "Stated rows", "Our rows", "Stated value", "Our value"], wrong)
        problems.append(f"{len(wrong)} filing(s) don't match their stated totals (part 4). "
                        "Open them on sec.gov: funds do make mistakes.")

    print("\n\n5. KNOWN ANSWERS, READ BY EYE ON SEC.GOV\n")
    confirmed = 0
    for what, cik, period, as_of, rows, value in KNOWN:
        got = db.execute("""
            SELECT count(*), coalesce(sum(value_usd), 0)::BIGINT
            FROM filings_as_of(?::DATE) f JOIN positions USING (accession)
            WHERE status = 'used' AND cik = ? AND period = ?::DATE""", [as_of, cik, period]).fetchone()
        if got == (0, 0):
            print(f"SKIP  {what}: not loaded")
        elif got == (rows, value):
            print(f"OK    {what}: {rows} entries, ${value:,}")
            confirmed += 1
        else:
            print(f"WRONG {what}: expected {rows} entries, ${value:,}; got {got[0]} and ${got[1]:,}")
            problems.append(f"Known answer is wrong: {what}")

    if not confirmed:
        problems.append("None of the known answers could be confirmed (part 5).")

    hiding = db.execute("""SELECT DISTINCT fund || ' ' || period FROM filing_status JOIN funds USING (cik)
                           WHERE status = 'used' AND hides_positions ORDER BY 1""").fetchall()
    if hiding:
        print("\nSome positions were kept confidential in: " + ", ".join(row[0] for row in hiding))

    print("\n\nRESULT\n")
    print("\n".join(f"LOOK AT: {p}" for p in problems) or "Everything checks out.")
    print(NOTICE)


if __name__ == "__main__":
    main()
