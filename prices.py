"""Daily prices for every stock, built from the files that save_prices.py downloads.

The exit game uses them for two things: a stock's worst real days, and how much it moved in its wildest month.
"""
from datetime import date
from pathlib import Path

import duckdb

from common import DB
from market import FILES

PRICES_DB = DB.parent / "prices.duckdb"


def build(files: Path = FILES, target: Path = PRICES_DB) -> int:
    """Put the saved days into one database. Returns how many trading days it holds."""
    if not list(files.glob("volume-*.json")):
        return 0
    part = target.with_suffix(".part")  # the app may be reading the old one
    part.unlink(missing_ok=True)
    with duckdb.connect(str(part)) as db:
        db.execute("""
            CREATE TABLE prices AS
            SELECT day, regexp_replace(ticker, '[^A-Z0-9]', '', 'g') AS key, max(shares) AS shares, arg_max(close, shares) AS close
            FROM (SELECT regexp_extract(filename, 'volume-(.{10})', 1)::DATE AS day, json->>0 AS ticker,
                         (json->>1)::DOUBLE AS shares, (json->>2)::DOUBLE AS close
                  FROM read_json(?, format='array', records=false, columns={'json': 'JSON'}, filename=true))
            WHERE NOT regexp_matches(ticker, '[a-z]') AND close > 0 GROUP BY ALL""", [str(files / "volume-*.json")])
        db.execute("CREATE TABLE splits (key VARCHAR, day DATE, old DOUBLE, new DOUBLE)")
        if list(files.glob("splits-*.json")):
            db.execute("""INSERT INTO splits SELECT DISTINCT regexp_replace(json->>0, '[^A-Z0-9]', '', 'g'), (json->>1)::DATE, (json->>2)::DOUBLE, (json->>3)::DOUBLE
                FROM read_json(?, format='array', records=false, columns={'json': 'JSON'}) WHERE NOT regexp_matches(json->>0, '[a-z]')""", [str(files / "splits-*.json")])
        # A change only counts between two trading days in a row. On a split day, the old price is put in new shares first.
        db.execute("""
            CREATE TABLE changes AS
            WITH calendar AS (SELECT day, row_number() OVER (ORDER BY day) AS n, lag(day) OVER (ORDER BY day) AS before
                              FROM (SELECT day FROM prices GROUP BY day HAVING count(*) > 0))
            SELECT p.key, p.day, c.n, p.close / (b.close * coalesce(s.old / s.new, 1)) - 1 AS change
            FROM prices p JOIN calendar c USING (day) JOIN prices b ON b.key = p.key AND b.day = c.before
            LEFT JOIN (SELECT key, day, product(old) AS old, product(new) AS new FROM splits GROUP BY ALL) s ON s.key = p.key AND s.day = p.day
            WHERE p.day - c.before <= 5""")
        # The wildest 20 trading days in a row. 1.4826 turns the middle move into a standard deviation, as in crowding.sql.
        db.execute("""
            CREATE TABLE rough AS
            SELECT key, max(move) AS move, arg_max(first, move) AS first, arg_max(day, move) AS last FROM (
                SELECT key, day, 1.4826 * median(abs(change)) OVER w AS move, min(day) OVER w AS first, count(*) OVER w AS days
                FROM changes WINDOW w AS (PARTITION BY key ORDER BY n RANGE BETWEEN 19 PRECEDING AND CURRENT ROW))
            WHERE days = 20 GROUP BY key""")
        days = db.execute("SELECT count(DISTINCT day) FROM prices").fetchone()[0]
    part.replace(target)
    return days


def rough_months() -> dict[str, tuple[float, date, date]]:
    """{ticker without dots: (normal daily move, first day, last day)} in each stock's wildest 20 trading days."""
    if not PRICES_DB.exists():
        return {}
    with duckdb.connect(str(PRICES_DB), read_only=True) as db:
        return {key: (move, first, last) for key, move, first, last in db.execute("SELECT * FROM rough WHERE move > 0").fetchall()}


def worst_days(key: str, count: int = 6) -> dict | None:
    """The biggest one-day falls we have for a stock, and the days they are picked from."""
    if not PRICES_DB.exists():
        return None
    with duckdb.connect(str(PRICES_DB), read_only=True) as db:
        first, last, days = db.execute("SELECT min(day), max(day), count(*) FROM changes WHERE key = ?", [key]).fetchone()
        found = db.execute("SELECT day, -change FROM changes WHERE key = ? AND change < 0 ORDER BY change, day LIMIT ?", [key, count]).fetchall()
    return {"first": first, "last": last, "days": days, "worst": [{"day": d, "fall": f} for d, f in found]} if days else None


def latest() -> dict[str, tuple[float, date]]:
    """{ticker without dots: (closing price, day)}, the newest one we have for each stock."""
    if not PRICES_DB.exists():
        return {}
    with duckdb.connect(str(PRICES_DB), read_only=True) as db:
        return {key: (close, day) for key, close, day in db.execute("SELECT key, arg_max(close, day), max(day) FROM prices GROUP BY key").fetchall()}
