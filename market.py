"""Stage 2, step 1: get ticker symbols and trading volume for one quarter.

    python market.py                         the newest quarter in your database
    python market.py --quarter 2026-06-30    another quarter

Where the numbers come from:
  Tickers   SEC fails-to-deliver files. They list CUSIP and ticker side by side.
  Volume    Massive (massive.com, free account): all US exchanges plus off-exchange trades.

The free plan allows 5 requests a minute, so the first run takes about 7 minutes.
You can stop it and run it again: finished parts are kept.
"""
import argparse
import csv
import getpass
import json
import os
import re
import sys
import tempfile
import time
import zipfile
from collections import deque
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin

import duckdb
import httpx

from common import MARKET_DB, ROOT, open_db
from download import fetch, friendly_errors, web_client

FILES = ROOT / "data" / "market"
FAILS_PAGE = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
MASSIVE = "https://api.massive.com"
DAYS = 20  # trading days to average, counting back from the quarter end: about one month


def key(symbol: str) -> str:
    """BRK.B and BRKB are the same stock, written two ways by two sources."""
    return "" if re.search("[a-z]", symbol) else re.sub("[^A-Z0-9]", "", symbol)


def find_links(html: str, page: str, pattern: str) -> list[str]:
    return sorted({urljoin(page, link) for link in re.findall(rf'href="([^"]*{pattern})"', html, re.I)})


class Massive:
    """Asks Massive for data, slowly enough for the free plan. The key is never printed or saved."""

    def __init__(self, api_key: str, web: httpx.Client, calls: int = 5, seconds: float = 61):
        self.api_key, self.web, self.calls, self.seconds = api_key, web, calls, seconds
        self.sent: deque[float] = deque()

    def get(self, link: str, params: dict | None = None) -> dict:
        if not link.startswith(MASSIVE + "/"):  # the key only ever goes to Massive
            sys.exit("Massive pointed to an address that isn't its own, so the download was stopped.")
        for _ in range(4):
            if len(self.sent) == self.calls:
                time.sleep(max(0, self.sent.popleft() + self.seconds - time.monotonic()))
            self.sent.append(time.monotonic())
            response = self.web.get(link, params=params, headers={"Authorization": f"Bearer {self.api_key}"})
            if response.status_code == 429:
                print("\nMassive asked us to slow down. Waiting one minute.")
                time.sleep(self.seconds)
                continue
            if response.status_code == 401:
                sys.exit("\nMassive didn't accept that key. Copy it again from your Massive dashboard.")
            if response.status_code == 403:
                sys.exit("\nYour Massive plan doesn't include this. The free plan goes back 2 years.")
            response.raise_for_status()
            return response.json()
        sys.exit("\nMassive keeps asking us to slow down. Wait a few minutes, then run this again.")

    def all_pages(self, path: str, params: dict) -> list[dict]:
        answer = self.get(MASSIVE + path, params)
        found = answer.get("results") or []
        while answer.get("next_url"):
            answer = self.get(answer["next_url"])
            found += answer.get("results") or []
            print(f"\r  {len(found):,} so far", end="", flush=True)
        return found


def keep(name: str, ask) -> list:
    """Use the saved copy if there is one. Otherwise ask, then save."""
    path = FILES / f"{name}.json"
    if path.exists():
        return json.loads(path.read_text())
    answer = ask()
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(answer))
    part.replace(path)
    return answer


def get_volume(massive: Massive, quarter: date) -> list[tuple]:
    """(day, ticker, shares, closing price) for the last 20 trading days up to the quarter end."""
    rows, days, day = [], 0, quarter

    def ask() -> list:
        # Not adjusted for splits: filings show the share counts of that day, before any later split.
        answer = massive.get(f"{MASSIVE}/v2/aggs/grouped/locale/us/market/stocks/{day}", {"adjusted": "false"})
        return [[r["T"], r["v"], r["c"]] for r in answer.get("results") or []]

    while days < DAYS:
        if (quarter - day).days > 45:
            sys.exit(f"\nMassive has too few trading days before {quarter}. The free plan goes back 2 years.")
        if day.weekday() < 5:
            found = keep(f"volume-{day}", ask)
            if found:  # an empty day was a holiday
                days += 1
                rows += [(str(day), *row) for row in found]
                print(f"\rVolume: {days} of {DAYS} trading days", end="", flush=True)
        day -= timedelta(1)
    print()
    return rows


def adjust_for_splits(rows: list[tuple], splits: list[list], quarter: date) -> list[tuple]:
    """If a stock split during those 20 days, count the earlier days in new shares too."""
    by_ticker: dict[str, list] = {}
    for ticker, day, old, new in splits:
        if day <= str(quarter):
            by_ticker.setdefault(ticker, []).append((day, new / old))
    result = []
    for day, ticker, shares, close in rows:
        for split_day, ratio in by_ticker.get(ticker, []):
            if day < split_day:
                shares, close = shares * ratio, close / ratio
        result.append((day, ticker, shares, close))
    return result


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


def save(quarter: date, volume: list[tuple], types: list, fails: list[tuple], target: Path) -> None:
    """volume: (day, ticker, shares, close). types: (ticker, type). fails: see read_fails."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, duckdb.connect(str(target)) as db:
        folder = Path(folder)
        insert(db, "v", "'day':'DATE','ticker':'VARCHAR','key':'VARCHAR','shares':'DOUBLE','close':'DOUBLE'",
               [(d, t, key(t), n, c) for d, t, n, c in volume if key(t)], folder)
        insert(db, "k", "'key':'VARCHAR','type':'VARCHAR'", [(key(t), k) for t, k in types if key(t) and k], folder)
        insert(db, "c", "'day':'VARCHAR','cusip':'VARCHAR','ticker':'VARCHAR','key':'VARCHAR','name':'VARCHAR','price':'DOUBLE'",
               [(d, c, t, key(t), n, p) for d, c, t, n, p in fails if key(t)], folder)
        db.execute("""
            DROP TABLE IF EXISTS volume;  -- from the first version, which counted too little
            CREATE TABLE IF NOT EXISTS daily_volume (quarter DATE, day DATE, key VARCHAR, ticker VARCHAR, shares DOUBLE, close DOUBLE);
            CREATE TABLE IF NOT EXISTS types (quarter DATE, key VARCHAR, type VARCHAR);
            CREATE TABLE IF NOT EXISTS tickers (quarter DATE, cusip VARCHAR, ticker VARCHAR, key VARCHAR,
                                                name VARCHAR, price DOUBLE, price_day DATE);
            BEGIN""")
        for table in ("daily_volume", "types", "tickers"):
            db.execute(f"DELETE FROM {table} WHERE quarter = ?", [quarter])
        db.execute("""INSERT INTO daily_volume SELECT ?::DATE, day, key, arg_max(ticker, shares), max(shares), arg_max(close, shares)
                      FROM v GROUP BY day, key""", [quarter])
        db.execute("INSERT INTO types SELECT ?::DATE, key, min(type) FROM k GROUP BY key", [quarter])
        db.execute("""
            INSERT INTO tickers
            SELECT ?::DATE, cusip, arg_max(ticker, day), arg_max(key, day), arg_max(name, day),
                   arg_max(price, day) FILTER (price IS NOT NULL),
                   strptime(max(day) FILTER (price IS NOT NULL), '%Y%m%d')::DATE
            FROM c WHERE day <= strftime(?::DATE, '%Y%m%d') GROUP BY cusip""", [quarter, quarter])
        db.execute("COMMIT")


def ask_for_key() -> str:
    found = os.getenv("MASSIVE_API_KEY", "").strip()
    if not found:
        print("Paste your Massive API key, then press Enter. It stays hidden as you paste, and it isn't saved.")
        found = getpass.getpass("Key: ").strip()
    if not found:
        sys.exit("No key was entered. You can find yours in your Massive dashboard.")
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quarter", type=date.fromisoformat, help="quarter end, like 2026-09-30")
    wanted = parser.parse_args().quarter
    with open_db() as db:
        periods = [row[0] for row in db.execute("SELECT DISTINCT period FROM holdings ORDER BY 1 DESC").fetchall()]
    quarter = wanted or periods[0]
    if quarter not in periods:
        sys.exit(f"Pick a quarter you have loaded: {', '.join(map(str, periods))}")
    months = [f"{quarter.year}{month:02d}" for month in range(quarter.month - 2, quarter.month + 1)]

    with web_client() as web, friendly_errors():
        page = web.get(FAILS_PAGE)
        page.raise_for_status()
        links = [link for month in months for link in find_links(page.text, FAILS_PAGE, rf"cnsfails{month}[ab][^\"/]*\.zip")]
        if not links:
            sys.exit(f"No ticker files found for that quarter.\n  {FAILS_PAGE}")
        fails = []
        for link in links:
            path = FILES / link.rsplit("/", 1)[1]
            fetch(web, link, path)
            fails += read_fails(path)

    api_key = ask_for_key()
    print("The free plan allows 5 requests a minute, so this takes about 7 minutes. It will pause now and then.")
    # A separate connection, because Massive has no need for your email.
    with httpx.Client(timeout=60) as web, friendly_errors():
        massive = Massive(api_key, web)
        volume = get_volume(massive, quarter)
        first = min(row[0] for row in volume)
        print("Splits")
        splits = keep(f"splits-{first}-{quarter}", lambda: [
            [r["ticker"], r["execution_date"], r["split_from"], r["split_to"]] for r in massive.all_pages(
                "/stocks/v1/splits", {"execution_date.gte": first, "execution_date.lte": str(quarter), "limit": 5000})])
        print("Types: company, ETF, warrant and so on")
        types = keep(f"types-{quarter}", lambda: [[r["ticker"], r.get("type")] for r in massive.all_pages(
            "/v3/reference/tickers", {"market": "stocks", "date": str(quarter), "limit": 1000})])
        print()
    save(quarter, adjust_for_splits(volume, splits, quarter), types, fails, MARKET_DB)
    print(f"Saved volume and tickers for {quarter}. Next: python check_crowding.py")


if __name__ == "__main__":
    main()
