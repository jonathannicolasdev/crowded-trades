"""Small things every script needs."""
import csv
import re
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
DB = ROOT / "data" / "crowded.duckdb"
MARKET_DB = ROOT / "data" / "market.duckdb"
FUNDS = ROOT / "funds.csv"

NOTICE = """
READ THIS WITH THE NUMBERS
- Short positions are MISSING. Form 13F does not include them, so a fund that looks
  bullish here may be hedged or even betting against the stock.
- Holdings are as of the quarter end. The public only saw them on the filing date.
- Options are never added to shares. Their value is that of the shares they cover,
  not what the fund paid.
- For learning, not a trading signal."""


def read_funds() -> list[dict]:
    """The funds marked "yes" in funds.csv."""
    with open(FUNDS, newline="", encoding="utf-8-sig") as file:
        rows = [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(file)]
    funds = [row for row in rows if row["include"].lower() == "yes"]
    ciks = [row["cik"].lstrip("0") for row in funds]
    if len(set(ciks)) != len(ciks):
        sys.exit("funds.csv lists the same CIK twice. Remove one of the lines.")
    return funds


def open_db() -> duckdb.DuckDBPyConnection:
    if not DB.exists():
        sys.exit("There is no database yet. Run: python build.py")
    return duckdb.connect(str(DB), read_only=True)


def open_all() -> duckdb.DuckDBPyConnection:
    """The holdings, the market data and the crowding rules together."""
    db = open_db()
    if not MARKET_DB.exists():
        sys.exit("There is no market data yet. Run: python market.py")
    db.execute(f"ATTACH '{str(MARKET_DB).replace(chr(39), chr(39) * 2)}' AS market (READ_ONLY)")
    if not db.execute("SELECT 1 FROM duckdb_tables() WHERE database_name = 'market' AND table_name = 'daily_volume'").fetchone():
        sys.exit("The volume source has changed. Run this again: python market.py")
    db.execute((ROOT / "crowding.sql").read_text())
    return db


def print_table(headers: list[str], rows: list[tuple]) -> None:
    """Numbers line up on the right, words on the left."""
    text = [["" if v is None else f"{v:,}" if isinstance(v, int) else str(v) for v in row] for row in rows]
    widths = [max(len(line[i]) for line in [headers, *text]) for i in range(len(headers))]
    number = re.compile(r"[-+]?[\d,.]+%?|split\?")
    right = [all(number.fullmatch(line[i]) for line in text if line[i]) for i in range(len(headers))]
    for line in [headers, ["-" * w for w in widths], *text]:
        print("  ".join(c.rjust(w) if r else c.ljust(w) for c, w, r in zip(line, widths, right)).rstrip())
