"""Stage 2, step 1: get ticker symbols and trading volume for one quarter.

    python market.py                         the newest quarter in your database
    python market.py --quarter 2026-06-30    another quarter

Where the numbers come from (all free, no account):
  Tickers               SEC fails-to-deliver files. They list CUSIP and ticker side by side.
  Volume on exchanges   SEC MIDAS "Metrics by Individual Security".
  Volume off exchanges  FINRA daily files. This is trading at brokers and in dark pools.
"""
import argparse
import csv
import io
import re
import sys
import tempfile
import time
import zipfile
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

import duckdb

from common import MARKET_DB, ROOT, open_db
from download import fetch, friendly_errors, web_client

FILES = ROOT / "data" / "market"
MIDAS_PAGE = "https://www.sec.gov/data-research/sec-markets-data/marketstructuredata-security"
FAILS_PAGE = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
FINRA = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{day}.txt"
DAYS = 20  # trading days to average, counting back from the quarter end: about one month


def key(symbol: str) -> str:
    """BRK.B, BRK/B and BRKB are the same stock, written three ways by three sources."""
    return "" if re.search("[a-z]", symbol) else re.sub("[^A-Z0-9]", "", symbol)


def find_links(html: str, page: str, pattern: str) -> list[str]:
    return sorted({urljoin(page, link) for link in re.findall(rf'href="([^"]*{pattern})"', html, re.I)})


def read_midas(path: Path, quarter: date) -> list[tuple]:
    """(day, ticker, kind, shares) for the last 20 trading days up to the quarter end."""
    with zipfile.ZipFile(path) as archive:
        name = max((i for i in archive.infolist() if i.filename.lower().endswith(".csv")),
                   key=lambda i: i.file_size, default=None)
        if not name:
            sys.exit(f"There is no CSV file in {path.name}.")
        with archive.open(name) as raw:
            lines = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
            header = next(lines)
            needed = ["Date", "Ticker", "Security", "LitVol('000)", "HiddenVol('000)"]
            if lost := set(needed) - set(header):
                sys.exit(f"{path.name} has changed. Missing columns: {', '.join(sorted(lost))}")
            d, t, s, lit, hidden = (header.index(name) for name in needed)
            rows = []
            for line in lines:
                day = line[d][:8]
                if day <= f"{quarter:%Y%m%d}":
                    # "Hidden" trades hit orders nobody could see. They are real trades, so both count.
                    shares = 1000 * (float(line[lit] or 0) + max(float(line[hidden] or 0), 0))
                    rows.append((day, line[t], line[s].upper(), shares))
    days = set(sorted({row[0] for row in rows})[-DAYS:])
    return [row for row in rows if row[0] in days]


def read_finra(path: Path) -> list[tuple]:
    rows = [line.split("|") for line in path.read_text(encoding="latin-1").splitlines()]
    if not rows or rows[0][:2] != ["Date", "Symbol"] or "TotalVolume" not in rows[0]:
        path.unlink()
        sys.exit(f"{path.name} isn't a FINRA volume file. Run this again.")
    total = rows[0].index("TotalVolume")
    found = [(r[0], r[1], float(r[total])) for r in rows[1:] if len(r) == len(rows[0])]  # the last line is a count
    if not found:
        path.unlink()
        sys.exit(f"{path.name} is empty. Run this again.")
    return found


def read_fails(path: Path) -> list[tuple]:
    """(day, CUSIP, ticker, name, price). We ignore the number of fails: we only want the names."""
    rows = []
    with zipfile.ZipFile(path) as archive:
        for line in archive.read(archive.namelist()[0]).decode("latin-1").splitlines():
            cells = line.split("|")
            if len(cells) >= 6 and re.fullmatch(r"\d{8}", cells[0]) and cells[2].strip():
                price = cells[-1].strip()
                rows.append((cells[0], cells[1].strip().upper().zfill(9), cells[2].strip(),
                             "|".join(cells[4:-1]).strip(), price if re.fullmatch(r"\d*\.?\d+", price) else ""))
    return rows


def insert(db, table: str, columns: str, rows: list[tuple], folder: Path) -> None:
    """Through a file, because adding hundreds of thousands of rows one by one is slow."""
    path = folder / f"{table}.csv"
    with open(path, "w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows(rows)
    db.execute(f"CREATE TEMP TABLE {table} AS SELECT * FROM read_csv(?, header=false, auto_detect=false, "
               f"delim=',', quote='\"', escape='\"', nullstr='', columns={{{columns}}})", [str(path)])


def save(quarter: date, midas: list[tuple], finra: list[tuple], fails: list[tuple], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    days = {row[0] for row in midas}
    finra = [row for row in finra if row[0] in days]
    with tempfile.TemporaryDirectory() as folder, duckdb.connect(str(target)) as db:
        folder = Path(folder)
        insert(db, "m", "'day':'VARCHAR','ticker':'VARCHAR','key':'VARCHAR','kind':'VARCHAR','shares':'DOUBLE'",
               [(d, t, key(t), k, v) for d, t, k, v in midas if key(t)], folder)
        insert(db, "f", "'day':'VARCHAR','key':'VARCHAR','shares':'DOUBLE'",
               [(d, key(t), v) for d, t, v in finra if key(t)], folder)
        insert(db, "c", "'day':'VARCHAR','cusip':'VARCHAR','ticker':'VARCHAR','key':'VARCHAR','name':'VARCHAR','price':'DOUBLE'",
               [(d, c, t, key(t), n, p) for d, c, t, n, p in fails if key(t)], folder)
        db.execute("""
            CREATE TABLE IF NOT EXISTS volume (quarter DATE, day DATE, key VARCHAR, ticker VARCHAR, kind VARCHAR,
                                               exchange_shares DOUBLE, off_exchange_shares DOUBLE);
            CREATE TABLE IF NOT EXISTS tickers (quarter DATE, cusip VARCHAR, ticker VARCHAR, key VARCHAR,
                                                name VARCHAR, price DOUBLE, price_day DATE);
            BEGIN""")
        db.execute("DELETE FROM volume WHERE quarter = ?", [quarter])
        db.execute("DELETE FROM tickers WHERE quarter = ?", [quarter])
        db.execute("""
            INSERT INTO volume
            SELECT ?::DATE, strptime(m.day, '%Y%m%d')::DATE, m.key, m.ticker, m.kind, m.shares, f.shares
            FROM (SELECT day, key, arg_max(ticker, shares) AS ticker, arg_max(kind, shares) AS kind,
                         max(shares) AS shares FROM m GROUP BY day, key) m
            LEFT JOIN (SELECT day, key, max(shares) AS shares FROM f GROUP BY day, key) f USING (day, key)""", [quarter])
        db.execute("""
            INSERT INTO tickers
            SELECT ?::DATE, cusip, arg_max(ticker, day), arg_max(key, day), arg_max(name, day),
                   arg_max(price, day) FILTER (price IS NOT NULL),
                   strptime(max(day) FILTER (price IS NOT NULL), '%Y%m%d')::DATE
            FROM c WHERE day <= strftime(?::DATE, '%Y%m%d') GROUP BY cusip""", [quarter, quarter])
        db.execute("COMMIT")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quarter", type=date.fromisoformat, help="quarter end, like 2026-09-30")
    with open_db() as db:
        periods = [row[0] for row in db.execute("SELECT DISTINCT period FROM holdings ORDER BY 1 DESC").fetchall()]
    quarter = parser.parse_args().quarter or periods[0]
    if quarter not in periods:
        sys.exit(f"Pick a quarter you have loaded: {', '.join(map(str, periods))}")

    number = (quarter.month + 2) // 3
    months = [f"{quarter.year}{month:02d}" for month in range(quarter.month - 2, quarter.month + 1)]
    with web_client() as web, friendly_errors():
        pages = {}
        for page in (MIDAS_PAGE, FAILS_PAGE):
            response = web.get(page)
            response.raise_for_status()
            pages[page] = response.text
        midas_links = find_links(pages[MIDAS_PAGE], MIDAS_PAGE, rf"individual_security_{quarter.year}_q{number}\d*\.zip")
        if not midas_links:
            sys.exit(f"The SEC hasn't published volume for the quarter ending {quarter} yet.\n  {MIDAS_PAGE}")
        fails_links = [link for month in months
                       for link in find_links(pages[FAILS_PAGE], FAILS_PAGE, rf"cnsfails{month}[ab][^\"/]*\.zip")]
        if not fails_links:
            sys.exit(f"No ticker files found for that quarter.\n  {FAILS_PAGE}")

        midas_path = FILES / midas_links[0].rsplit("/", 1)[1]
        fetch(web, midas_links[0], midas_path)
        fails = []
        for link in fails_links:
            path = FILES / link.rsplit("/", 1)[1]
            fetch(web, link, path)
            fails += read_fails(path)
        midas = read_midas(midas_path, quarter)
        finra = []
        for day in sorted({row[0] for row in midas}):
            path = FILES / f"CNMSshvol{day}.txt"
            if not path.exists():
                time.sleep(0.3)  # no need to hurry
            fetch(web, FINRA.format(day=day), path)
            finra += read_finra(path)
    save(quarter, midas, finra, fails, MARKET_DB)
    print(f"Saved volume and tickers for {quarter}. Next: python check_crowding.py")


if __name__ == "__main__":
    main()
