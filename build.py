"""Step 2: build data/crowded.duckdb from the zips in data/raw.

    python build.py

It starts from scratch each time, so run it again after changing funds.csv or adding zips.
"""
import io
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import duckdb

from common import DB, RAW, ROOT, read_funds

# The columns we use. The SEC has added others over the years, so we pick ours by name.
TABLES = {
    "SUBMISSION": ["ACCESSION_NUMBER", "FILING_DATE", "SUBMISSIONTYPE", "CIK", "PERIODOFREPORT"],
    "COVERPAGE": ["ACCESSION_NUMBER", "AMENDMENTNO", "AMENDMENTTYPE", "FILINGMANAGER_NAME", "REPORTTYPE"],
    "SUMMARYPAGE": ["ACCESSION_NUMBER", "TABLEENTRYTOTAL", "TABLEVALUETOTAL", "ISCONFIDENTIALOMITTED"],
    "INFOTABLE": ["ACCESSION_NUMBER", "INFOTABLE_SK", "NAMEOFISSUER", "TITLEOFCLASS", "CUSIP", "VALUE",
                  "SSHPRNAMT", "SSHPRNAMTTYPE", "PUTCALL"],
}


def copy_rows(archive: zipfile.ZipFile, table: str, wanted: set[str], column: str, out: Path) -> set[str]:
    """Copy the rows we want from one SEC table to a small file. Returns their accession numbers.

    A data set covers every manager in the US, so we read it line by line and keep only our funds.
    """
    member = next((n for n in archive.namelist() if n.upper().rsplit("/", 1)[-1] == f"{table}.TSV"), None)
    if not member:
        sys.exit(f"{table}.tsv is missing from {archive.filename}. Delete that zip and download it again.")
    found = set()
    with archive.open(member) as raw, open(out, "a", encoding="utf-8", newline="\n") as file:
        lines = io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace", newline="\n")
        header = next(lines).rstrip("\r\n").upper().split("\t")
        if lost := set(TABLES[table]) - set(header):
            sys.exit(f"{table} in {archive.filename} has no column {', '.join(sorted(lost))}.")
        key, picked = header.index(column), [header.index(name) for name in TABLES[table]]
        for line in lines:
            cells = line.rstrip("\r\n").split("\t")
            if len(cells) <= key or cells[key].lstrip("0") not in wanted:
                continue
            if len(cells) != len(header):
                # Only free text at the end of a cover page may be cut short by a line break.
                if table != "COVERPAGE" or len(cells) > len(header):
                    sys.exit(f"Unreadable row in {table} of {archive.filename}: {line[:120]!r}")
                cells += [""] * (len(header) - len(cells))
            found.add(cells[picked[0]].lstrip("0"))
            file.write("\t".join(cells[i] for i in picked) + "\n")
    return found


def load(db: duckdb.DuckDBPyConnection, folder: Path) -> None:
    for table, names in TABLES.items():
        columns = "{" + ", ".join(f"'{name}': 'VARCHAR'" for name in names) + "}"
        db.execute(f"""
            CREATE TEMP TABLE {table} AS
            SELECT DISTINCT * FROM read_csv(?, delim='\t', header=false,
                                            quote='', escape='', nullstr='', auto_detect=false,
                                            columns={columns})
        """, [str(folder / table)])
    db.execute("""
        CREATE TABLE filings AS
        SELECT s.ACCESSION_NUMBER                               AS accession,
               ltrim(s.CIK, '0')                                AS cik,
               c.FILINGMANAGER_NAME                             AS name_as_filed,
               s.SUBMISSIONTYPE                                 AS form,
               c.REPORTTYPE                                     AS report_type,
               strptime(s.PERIODOFREPORT, '%d-%b-%Y')::DATE     AS period,
               strptime(s.FILING_DATE, '%d-%b-%Y')::DATE        AS filing_date,
               s.SUBMISSIONTYPE LIKE '13F-HR%'                  AS has_holdings,
               s.SUBMISSIONTYPE LIKE '%/A'                      AS is_amendment,
               c.AMENDMENTNO::INTEGER                           AS amendment_no,
               CASE WHEN s.SUBMISSIONTYPE NOT LIKE '%/A'        THEN 'original'
                    WHEN upper(c.AMENDMENTTYPE) LIKE '%RESTATE%' THEN 'restatement'
                    WHEN upper(c.AMENDMENTTYPE) LIKE '%NEW%'     THEN 'new holdings'
                    ELSE 'unknown' END                          AS role,
               coalesce(upper(p.ISCONFIDENTIALOMITTED) IN ('Y', 'TRUE', '1'), false) AS hides_positions,
               p.TABLEENTRYTOTAL::BIGINT                        AS stated_rows,
               p.TABLEVALUETOTAL::BIGINT                        AS stated_value
        FROM SUBMISSION s
        JOIN COVERPAGE c USING (ACCESSION_NUMBER)
        LEFT JOIN SUMMARYPAGE p USING (ACCESSION_NUMBER)
    """)
    db.execute("""
        CREATE TABLE positions AS
        SELECT i.ACCESSION_NUMBER   AS accession,
               lpad(upper(trim(i.CUSIP)), 9, '0') AS cusip,  -- some funds lose the leading zeros
               i.NAMEOFISSUER       AS issuer,
               i.TITLEOFCLASS       AS title,
               CASE WHEN upper(i.PUTCALL) = 'PUT'           THEN 'PUT'
                    WHEN upper(i.PUTCALL) = 'CALL'          THEN 'CALL'
                    WHEN i.PUTCALL IS NOT NULL              THEN error('Unknown PUTCALL: ' || i.PUTCALL)
                    WHEN upper(i.SSHPRNAMTTYPE) = 'PRN'     THEN 'DEBT'
                    ELSE 'SHARES' END                       AS kind,
               i.SSHPRNAMT::BIGINT  AS amount,
               i.VALUE::BIGINT      AS value_as_filed,
               -- Values were filed in thousands of dollars until January 3, 2023.
               i.VALUE::BIGINT * CASE WHEN f.filing_date < DATE '2023-01-03' THEN 1000 ELSE 1 END AS value_usd
        FROM INFOTABLE i JOIN filings f ON f.accession = i.ACCESSION_NUMBER
    """)
    db.execute((ROOT / "rules.sql").read_text())


def build(zips: list[Path], funds: list[dict], target: Path) -> None:
    ciks = {fund["cik"].lstrip("0") for fund in funds}
    new = target.with_suffix(".new")
    new.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        folder, seen = Path(folder), set()
        for path in zips:
            started = time.time()
            with zipfile.ZipFile(path) as archive:
                ours = copy_rows(archive, "SUBMISSION", ciks, "CIK", folder / "SUBMISSION")
                for table in list(TABLES)[1:]:  # "seen" stops a filing in two zips from counting twice
                    copy_rows(archive, table, ours - seen, "ACCESSION_NUMBER", folder / table)
                seen |= ours
            print(f"Read {path.name}: {len(ours)} filings from your funds ({time.time() - started:.0f}s)")
        with duckdb.connect(str(new)) as db:
            db.execute("CREATE TABLE funds (cik VARCHAR PRIMARY KEY, fund VARCHAR, style VARCHAR)")
            db.executemany("INSERT INTO funds VALUES (?, ?, ?)",
                           [(f["cik"].lstrip("0"), f["fund"], f["style"]) for f in funds])
            load(db, folder)
    new.replace(target)  # the old database stays until the new one is complete


def main() -> None:
    zips = sorted(RAW.glob("*form13f.zip"))
    if not zips:
        sys.exit("No data sets in data/raw. Run: python download.py")
    try:
        build(zips, read_funds(), DB)
    except duckdb.IOException as error:
        sys.exit(f"The database is open in another program. Close it and try again.\n{error}")
    print(f"Saved {DB.relative_to(ROOT)}. Next: python check.py")


if __name__ == "__main__":
    main()
