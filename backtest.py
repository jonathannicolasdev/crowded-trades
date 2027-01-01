"""Stage 5: when the market dropped, did crowded stocks fall more than similar ones?

    python backtest.py            run the test and save the result for the app
    python backtest.py --check    only show whether everything it needs is there

HOW IT WORKS
  1. Each quarter, wait until the funds have filed. Rank the stocks using only filings and prices known that day.
  2. The top 10% is "crowded". Each crowded stock is paired with the 3 most similar stocks that aren't:
     same industry, and a similar size, sensitivity to the market, wobble and recent run.
  3. Hold both groups until the next ranking, and compare them when the market falls.

These choices were fixed before any result was seen. The other versions are printed too, so nothing is hidden.
"""
import argparse
import json
import re
import sys
from bisect import bisect_left
from datetime import date, timedelta
from math import sqrt

import duckdb
import numpy as np

from common import DB, MARKET_DB, NOTICE, ROOT, print_table
from download import fetch, friendly_errors, web_client
from market import FAILS_PAGE, FILES, find_links, key, read_fails
from prices import PRICES_DB

RESULT = DB.parent / "backtest.json"
STOCKS = DB.parent / "backtest_stocks.json"  # the same drops, one stock at a time
DROP = 0.05       # a market drop: at least 5% from a high
BAD_DAY = 0.015   # a bad day: the market falls 1.5% or more
PAIRS = 3         # similar stocks for each crowded one
TOO_FAR = 1.0     # how different a pair may be, in standard deviations per measure
MIN_FUNDS = 3

VERSIONS = {  # name: (what to rank by, leave out broad funds, share that counts as crowded)
    "main": ("score", False, 0.10),
    "top 5%": ("score", False, 0.05),
    "top 20%": ("score", False, 0.20),
    "without broad funds": ("score", True, 0.10),
    "most owners only": ("funds", False, 0.10),
    "longest to sell only": ("days_to_sell", False, 0.10),
}


# ---------- what was known when

def connect() -> duckdb.DuckDBPyConnection:
    db = duckdb.connect()
    for path, name in ((DB, "c"), (PRICES_DB, "p")):
        db.execute(f"ATTACH '{str(path).replace(chr(39), chr(39) * 2)}' AS {name} (READ_ONLY)")
    db.execute("ATTACH ':memory:' AS market")
    db.execute("""CREATE TABLE market.daily_volume (quarter DATE, day DATE, key VARCHAR, ticker VARCHAR, shares DOUBLE, close DOUBLE);
                  CREATE TABLE market.types (quarter DATE, key VARCHAR, type VARCHAR);
                  CREATE TABLE market.tickers (quarter DATE, cusip VARCHAR, ticker VARCHAR, key VARCHAR);
                  CREATE TABLE market.names (day DATE, cusip VARCHAR, ticker VARCHAR, key VARCHAR);
                  USE c""")
    for name in ("crowding.sql", "backtest.sql"):  # the same ranking as the app
        db.execute((ROOT / name).read_text())
    return db


def ranking_days(db) -> list[tuple[date, date, date]]:
    """(quarter, the one before, ranking day). The ranking waits for 90% of the funds, and at most until day 60."""
    days = [d for d, in db.execute("SELECT DISTINCT day FROM p.prices ORDER BY day").fetchall()]
    filed: dict[date, list[date]] = {}
    for period, first in db.execute("""SELECT period, min(filing_date) FROM filings WHERE has_holdings AND role = 'original'
                                       GROUP BY cik, period ORDER BY ALL""").fetchall():
        filed.setdefault(period, []).append(first)
    found = []
    quarters = sorted(filed)
    for before, quarter in zip(quarters, quarters[1:]):
        if (quarter - before).days > 100:
            continue
        for day in days[bisect_left(days, quarter + timedelta(46)):]:
            ready = sum(f < day for f in filed[quarter])  # a filing counts from the day after it arrived
            if ready >= 0.9 * len(filed[before]) or day >= quarter + timedelta(60):
                if day <= quarter + timedelta(75) and days.index(day) >= 20:
                    found.append((quarter, before, day))
                break
    return found


def snapshot(db, quarter: date, before: date, day: date) -> list[dict]:
    """Every stock at least one fund owned, with its crowding and behaviour as known on that day."""
    known = day - timedelta(1)
    db.execute("DELETE FROM market.daily_volume; DELETE FROM market.tickers")
    db.execute("INSERT INTO market.daily_volume FROM volume_before(?, ?)", [quarter, day])
    # A name is taken from the newest list before that day, or the first one after it.
    db.execute("""INSERT INTO market.tickers SELECT ?::DATE, cusip, arg_min(ticker, far), arg_min(key, far) FROM (
        SELECT *, CASE WHEN day <= ?::DATE THEN ?::DATE - day ELSE 100000 + (day - ?::DATE) END AS far FROM market.names) GROUP BY cusip""",
               [quarter, day, day, day])
    rows = db.execute("""
        WITH held AS (SELECT cusip, count(shares) AS funds, count(shares) FILTER (style NOT IN ('multi-manager', 'quant')) AS focused_funds
                      FROM positions_in(?, ?, ?, false) GROUP BY cusip HAVING count(shares) > 0),
        everyone AS (SELECT * FROM crowding(?, ?, ?, false, 0.2, ?)),
        focused AS (SELECT * FROM crowding(?, ?, ?, true, 0.2, ?))
        SELECT s.cusip, s.ticker, s.issuer, t.key, h.funds, h.focused_funds, a.score, f.score, a.days_to_sell, b.* EXCLUDE (key)
        FROM held h JOIN securities(?, ?) s USING (cusip) JOIN market.tickers t USING (cusip) JOIN behaviour(?) b ON b.key = t.key
        LEFT JOIN everyone a USING (cusip) LEFT JOIN focused f USING (cusip)
        WHERE s.type = 'STOCK' ORDER BY h.funds DESC, s.cusip""",
                      [quarter, before, known, *[quarter, before, known, MIN_FUNDS] * 2, quarter, known, day])
    names = ["cusip", "ticker", "issuer", "key", "funds", "focused_funds", "score", "focused_score", "days_to_sell",
             "days", "beta", "wobble", "run", "industry", "traded", "price"]
    seen, stocks = set(), []
    for row in rows.fetchall():
        stock = dict(zip(names, row))
        if stock["key"] not in seen:  # two CUSIPs with one ticker, after a name change
            seen.add(stock["key"])
            stocks.append(stock)
    return stocks


# ---------- crowded stocks and their twins

def groups(stocks: list[dict], version: str) -> tuple[list[dict], list[dict]]:
    """The crowded stocks, and the ones that aren't. The stocks in between are left out, because they are a bit of both."""
    by, focused, share = VERSIONS[version]
    field, count = ("focused_score", "focused_funds") if focused else (by, "funds")
    rated = sorted((s for s in stocks if s["score" if not focused else field] is not None and s[count] >= MIN_FUNDS and s[field] is not None),
                   key=lambda s: (-s[field], s["cusip"]))
    top = max(1, round(len(rated) * share))
    chosen = {s["cusip"] for s in rated}
    return rated[:top], rated[max(top, (len(rated) + 1) // 2):] + [s for s in stocks if s["cusip"] not in chosen and s[count] < MIN_FUNDS]


def pair(crowded: list[dict], others: list[dict]) -> list[tuple[dict, list[dict]]]:
    """For each crowded stock, the most similar others in the same industry. None at all if nothing is close."""
    def measures(s):
        return [np.log(s["traded"]), s["beta"], np.log(s["wobble"]), s["run"]]

    if not crowded or not others:
        return []
    table = np.array([measures(s) for s in others])
    # Typical spread, measured so that a few odd stocks don't stretch it.
    spread = (np.percentile(table, 84, axis=0) - np.percentile(table, 16, axis=0)) / 2
    spread[spread == 0] = 1
    industry = np.array([s["industry"] for s in others])
    found = []
    for stock in crowded:
        far = np.sqrt((((table - np.array(measures(stock))) / spread) ** 2).mean(axis=1))
        same = np.flatnonzero((industry == stock["industry"]) & (far <= TOO_FAR))
        same = [i for i in same[np.argsort(far[same], kind="stable")] if others[i]["cusip"][:6] != stock["cusip"][:6]]  # not its own other class
        if same:
            found.append((stock, [others[i] for i in same[:PAIRS]]))
    return found


# ---------- what happened next

def market_drops(closes: list[tuple[date, float]]) -> list[tuple[date, date]]:
    """(the high, the low) of each fall of 5% or more. A drop is over once the market is up 5% from its low."""
    found, high, low = [], closes[0], None
    for day, close in closes:
        if low:
            if close < low[1]:
                low = (day, close)
            elif close >= low[1] * (1 + DROP):
                found.append((high[0], low[0]))
                high, low = (day, close), None
        elif close > high[1]:
            high = (day, close)
        elif close <= high[1] * (1 - DROP):
            low = (day, close)
    return found + ([(high[0], low[0])] if low else [])


def falls(db, keys: set[str], start: date, end: date) -> dict[str, float]:
    """Each stock's change between two closes. A stock that stopped trading keeps its last price."""
    rows = db.execute("""
        SELECT a.key, arg_max(b.close, b.day) / any_value(a.close)
            * coalesce((SELECT product(new / old) FROM (SELECT DISTINCT * FROM p.splits) s WHERE s.key = a.key AND s.day > ?::DATE AND s.day <= max(b.day)), 1) - 1
        FROM p.prices a JOIN p.prices b ON b.key = a.key AND b.day BETWEEN ? AND ?
        WHERE a.day = ? AND a.key IN (SELECT unnest(?)) GROUP BY a.key""", [start, start, end, start, sorted(keys)]).fetchall()
    return {k: min(change, 1.0) for k, change in rows}


def lean(stock: dict, others: list[dict]) -> float:
    """Pairs are close, not identical. This is how much more a stock moved with the market than its similar ones,
    as measured on the ranking day. It is taken out, so a difference in sensitivity isn't mistaken for crowding."""
    return stock["beta"] - float(np.mean([o["beta"] for o in others]))


def daily_gap(db, pairs, start: date, end: date | None) -> dict[date, tuple[float, float]]:
    """{day: (crowded, similar)}: the average change of both groups on each day after the ranking."""
    rows = [(p, s["key"], True, 1.0, lean(s, others)) for p, (s, others) in enumerate(pairs)]
    rows += [(p, o["key"], False, 1 / len(others), None) for p, (_, others) in enumerate(pairs) for o in others]
    if not rows:
        return {}
    db.execute("CREATE OR REPLACE TEMP TABLE members (pair INTEGER, key VARCHAR, crowded BOOLEAN, weight DOUBLE, lean DOUBLE)")
    db.executemany("INSERT INTO members VALUES (?, ?, ?, ?, ?)", rows)
    return {d: (a, b) for d, a, b in db.execute("""
        SELECT day, avg(a), avg(b + coalesce(lean * m.change, 0)) FROM (
            SELECT day, pair, sum(least(change, 1) * weight) FILTER (crowded) / sum(weight) FILTER (crowded) AS a,
                   sum(least(change, 1) * weight) FILTER (NOT crowded) / sum(weight) FILTER (NOT crowded) AS b, max(lean) AS lean
            FROM p.changes JOIN members USING (key) WHERE day > ? AND day <= ? GROUP BY day, pair)
        LEFT JOIN (SELECT day, change FROM p.changes WHERE key = 'SPY') m USING (day)
        WHERE a IS NOT NULL AND b IS NOT NULL GROUP BY day ORDER BY day""", [start, end or date.max]).fetchall()}


def one_by_one(db, plan, snapshots: list[list[dict]], drops, market: dict, level_on: dict) -> dict[str, dict]:
    """{ticker without dots: what it did in each drop and on the bad days}. Each stock is compared with its own similar ones."""
    result: dict[str, dict] = {}
    for i, (_, _, day) in enumerate(plan):
        stocks = snapshots[i]
        end = plan[i + 1][2] if i + 1 < len(plan) else date.max
        mine = [(a, b) for a, b in drops if day <= a < end]
        bad = [d for d, change in market.items() if day < d <= end and change <= -BAD_DAY]
        if not mine and not bad:
            continue
        rated = sorted((s for s in stocks if s["score"] is not None), key=lambda s: (-s["score"], s["cusip"]))
        place = {s["cusip"]: n for n, s in enumerate(rated, 1)}
        twins = {s["cusip"]: others for s, others in pair(stocks, groups(stocks, "main")[1])}
        keys = {s["key"] for s in stocks}
        fell = [(a, b, falls(db, keys, a, b)) for a, b in mine]
        on_day: dict[str, dict] = {}
        for k, d, change in db.execute("SELECT key, day, least(change, 1) FROM p.changes WHERE day IN (SELECT unnest(?))", [bad]).fetchall():
            on_day.setdefault(k, {})[d] = change

        for s in stocks:
            others = twins.get(s["cusip"], [])
            extra = lean(s, others) if others else 0.0
            line = result.setdefault(s["key"], {"ticker": s["ticker"], "name": s["issuer"], "drops": [], "bad": []})
            line |= {"ticker": s["ticker"], "name": s["issuer"]}
            for a, b, change in fell:
                if s["key"] not in change:
                    continue
                theirs = [change[o["key"]] for o in others if o["key"] in change]
                size = level_on[b] / level_on[a] - 1
                line["drops"].append({
                    "start": a, "end": b, "market": size, "stock": change[s["key"]], "similar": float(np.mean(theirs)) + extra * size if theirs else None,
                    "funds": s["funds"], "place": place.get(s["cusip"]), "of": len(rated), "crowded": place.get(s["cusip"], len(rated) + 1) <= max(1, round(len(rated) * VERSIONS["main"][2])),
                    "beta": s["beta"], "ranking": day, "twins": [o["ticker"] for o in others]})
            for d in bad:
                theirs = [on_day[o["key"]][d] for o in others if d in on_day.get(o["key"], {})]
                if d in on_day.get(s["key"], {}):
                    line["bad"].append((market[d], on_day[s["key"]][d], float(np.mean(theirs)) + extra * market[d] if theirs else None))
    for line in result.values():
        days, both = line["bad"], [b for b in line["bad"] if b[2] is not None]
        line["bad"] = {"count": len(days), "market": float(np.mean([b[0] for b in days])) if days else None, "stock": float(np.mean([b[1] for b in days])) if days else None,
                       "matched": average([b[1] - b[2] for b in both])}
    return result


def average(values: list[float]) -> dict:
    """The average, and the range the true value is probably in (95%). Each DAY counts once, because stocks fall together."""
    n = len(values)
    if n < 2:
        return {"count": n, "gap": values[0] if values else None, "low": None, "high": None}
    mean, error = float(np.mean(values)), float(np.std(values, ddof=1)) / sqrt(n)
    wide = 1.96 + 2.4 / (n - 1) + 5 / (n - 1) ** 2  # a little wider for few days, like Student's t
    return {"count": n, "gap": mean, "low": mean - wide * error, "high": mean + wide * error}


def verdict(bad: dict, drops: list[dict]) -> str:
    """Decided by rule, not by eye."""
    worse = sum(d["gap"] < 0 for d in drops)
    if bad["low"] is None:
        return "not enough"
    if bad["high"] < 0:
        return "yes" if not drops or worse * 2 > len(drops) else "mixed"
    if bad["low"] > 0:
        return "opposite" if not drops or worse * 2 < len(drops) else "mixed"
    return "unclear"


def run(db) -> tuple[dict, dict]:
    market = dict(db.execute("SELECT day, change FROM p.changes WHERE key = 'SPY' ORDER BY day").fetchall())
    closes, level = [], 1.0
    for day, change in market.items():
        level *= 1 + change
        closes.append((day, level))
    level_on = dict(closes)
    plan = ranking_days(db)
    if not plan:
        sys.exit("There is no quarter to test. Run: python backtest.py --check")
    first = plan[0][2]
    drops = market_drops([c for c in closes if c[0] >= first])

    rankings, snapshots, paired = [], [], {name: [] for name in VERSIONS}
    for i, (quarter, before, day) in enumerate(plan):
        stocks = snapshot(db, quarter, before, day)
        snapshots.append(stocks)
        line = {"quarter": quarter, "day": day, "stocks": len(stocks)}
        for name in VERSIONS:
            crowded, others = groups(stocks, name)
            paired[name].append(pair(crowded, others))
            if name == "main":
                line |= {"crowded": len(crowded), "paired": len(paired[name][-1]), "others": len(others)}
        rankings.append(line)
        print(f"Ranked {quarter} as known on {day}: {line['crowded']} crowded stocks, {line['paired']} with a similar one", flush=True)

    results = {}
    for name, rounds in paired.items():
        gaps: dict[date, float] = {}
        for i, pairs in enumerate(rounds):
            end = plan[i + 1][2] if i + 1 < len(plan) else None
            gaps |= {d: a - b for d, (a, b) in daily_gap(db, pairs, plan[i][2], end).items()}
        in_drop = {d for d in gaps for start, end in drops if start < d <= end}
        found = []
        for start, end in drops:
            i = max(n for n, (_, _, day) in enumerate(plan) if day <= start)  # the ranking already in use at the high
            change = falls(db, {s["key"] for c, o in rounds[i] for s in (c, *o)}, start, end)
            fell = level_on[end] / level_on[start] - 1
            lines = [(c, change[c["key"]], float(np.mean([change[s["key"]] for s in o if s["key"] in change])) + lean(c, o) * fell)
                     for c, o in rounds[i] if c["key"] in change and any(s["key"] in change for s in o)]
            if not lines:
                continue
            length = sum(start < d <= end for d in market)
            calm = [d for d in gaps if d not in in_drop]
            order = sorted(gaps)
            usual = [sum(gaps[d] for d in order[j:j + length]) for j in range(len(order) - length + 1)
                     if not in_drop & set(order[j:j + length])] if calm else []
            found.append({
                "start": start, "end": end, "days": length, "market": fell,
                "ranking": plan[i][2], "pairs": len(lines),
                "crowded": float(np.mean([a for _, a, _ in lines])), "similar": float(np.mean([b for _, _, b in lines])),
                "gap": float(np.mean([a - b for _, a, b in lines])), "middle_gap": float(np.median([a - b for _, a, b in lines])),
                "worse": sum(a < b for _, a, b in lines),
                "usual": [float(np.percentile(usual, 5)), float(np.percentile(usual, 95))] if len(usual) >= 20 else None,
                "examples": [{"ticker": c["ticker"], "name": c["issuer"], "funds": c["funds"], "crowded": a, "similar": b} for c, a, b in lines[:8]],
            })
        bad = {d: g for d, g in gaps.items() if market.get(d, 0) <= -BAD_DAY}
        summary = {"bad": average(list(bad.values())), "other": average([g for d, g in gaps.items() if d not in bad]),
                   "drops": found, "drop_gap": float(np.mean([d["gap"] for d in found])) if found else None}
        results[name] = summary | {"verdict": verdict(summary["bad"], found),
                                   "bad_days": [{"day": d, "market": market[d], "gap": g} for d, g in bad.items()]}

    print("Looking at each stock on its own", flush=True)
    singles = one_by_one(db, plan, snapshots, drops, market, level_on)
    everyone = [(c, o) for pairs in paired["main"] for c, o in pairs]
    def typical(field):
        return {"crowded": float(np.median([c[field] for c, _ in everyone])), "similar": float(np.median([s[field] for _, o in everyone for s in o]))}
    return {
        "made": date.today(), "first": first, "last": closes[-1][0], "drop": DROP, "bad_day": BAD_DAY, "rankings": rankings,
        **results["main"],
        "similar": {f: typical(f) for f in ("traded", "beta", "wobble", "run", "funds")} if everyone else {},
        "versions": [{"name": n, **{k: r[k] for k in ("bad", "drop_gap", "verdict")}, "worse": sum(d["gap"] < 0 for d in r["drops"]),
                      "drops": len(r["drops"])} for n, r in results.items()],
    }, singles


# ---------- getting ready

def missing() -> list[str]:
    """What still has to be done first, as sentences with the command to run."""
    if not DB.exists() or not PRICES_DB.exists() or not MARKET_DB.exists():
        return ["Run stages 1 and 2 first, then: python save_prices.py"]
    with connect() as db:
        first = db.execute("SELECT min(day) FROM p.prices").fetchone()[0]
        have = {d for d, in db.execute("SELECT DISTINCT period FROM filings WHERE has_holdings").fetchall()}
    # The first useful ranking needs 20 days of prices. It also needs the quarter before it, to see what changed.
    wanted, quarter = [], date(first.year - 1, 9, 30)
    while quarter < max(have):
        wanted.append(quarter)
        following = quarter + timedelta(100)
        month = (following.month - 1) // 3 * 3
        quarter = date(following.year, month, 30 if month in (6, 9) else 31) if month else date(following.year - 1, 12, 31)
    lost = [q for q in wanted if q + timedelta(46) >= first - timedelta(70) and q not in have]
    if not lost:
        return []
    sets = (max(have) - min(lost)).days // 91 + 1
    return [f"Older filings are missing ({', '.join(map(str, lost))}). Run: python download.py --sets {sets} and then: python build.py"]


def load_names(db) -> None:
    """Tickers for each CUSIP over time, from the SEC lists, plus the security types from stage 2."""
    first, last = db.execute("SELECT min(day), max(day) FROM p.prices").fetchone()
    months, month = [], date(first.year - 1, 10, 1)
    while month <= last:
        months.append(f"{month.year}{month.month:02d}")
        month = (month + timedelta(32)).replace(day=1)
    lists = {m.group(1): p for p in FILES.glob("cnsfails*.zip") if (m := re.search(r"cnsfails(\d{6}[ab])", p.name))}
    if any(m + half not in lists for m in months[:-1] for half in "ab"):
        print("Getting the SEC's ticker lists. This happens once.")
        with web_client() as web, friendly_errors():
            page = web.get(FAILS_PAGE)
            page.raise_for_status()
            for m in months:
                for link in find_links(page.text, FAILS_PAGE, rf"cnsfails{m}[ab][^\"/]*\.zip"):
                    fetch(web, link, FILES / link.rsplit("/", 1)[1])
    names = sorted({(f"{d[:4]}-{d[4:6]}-{d[6:]}", c, t, key(t)) for path in FILES.glob("cnsfails*.zip")
                    if (m := re.search(r"cnsfails(\d{6})", path.name)) and m[1] in months for d, c, t, _, _ in read_fails(path) if key(t)})
    folder = FILES / "names.csv"
    folder.write_text("\n".join(",".join(row) for row in names), encoding="utf-8")
    db.execute("INSERT INTO market.names SELECT * FROM read_csv(?, header=false, columns={'d':'DATE','c':'VARCHAR','t':'VARCHAR','k':'VARCHAR'})", [str(folder)])
    folder.unlink()
    db.execute(f"ATTACH '{str(MARKET_DB).replace(chr(39), chr(39) * 2)}' AS stage2 (READ_ONLY)")
    for quarter, _, _ in ranking_days(db):
        db.execute("INSERT INTO market.types SELECT ?::DATE, key, any_value(type) FROM stage2.types WHERE quarter = (SELECT max(quarter) FROM stage2.types) GROUP BY key", [quarter])


def percent(value: float | None, digits: int = 1) -> str:
    return "" if value is None else f"{value * 100:+.{digits}f}%"


ANSWERS = {
    "yes": "YES. Crowded stocks fell more than similar ones.",
    "unclear": "NO CLEAR DIFFERENCE. Crowded stocks did not clearly fall more than similar ones.",
    "opposite": "NO. Crowded stocks fell less than similar ones.",
    "mixed": "MIXED. The bad days and the bigger drops point in different directions.",
    "not enough": "There were too few bad days to say anything.",
}


def show(result: dict) -> None:
    bad = result["bad"]
    print(f"\n{ANSWERS[result['verdict']]}\n\nTested from {result['first']} to {result['last']}, with {len(result['rankings'])} rankings.\n")
    print(f"MARKET DROPS of {DROP:.0%} or more")
    print_table(["From", "To", "Market", "Crowded", "Similar", "Gap", "Worse"],
                [(d["start"], d["end"], percent(d["market"]), percent(d["crowded"]), percent(d["similar"]), percent(d["gap"]),
                  f"{d['worse']} of {d['pairs']}") for d in result["drops"]])
    if bad["low"] is not None:
        print(f"\nBAD DAYS: on {bad['count']} days the market fell {BAD_DAY:.1%} or more. Crowded stocks did {percent(bad['gap'], 2)} compared with similar ones.")
        print(f"The true value is probably between {percent(bad['low'], 2)} and {percent(bad['high'], 2)}. On all other days it was {percent(result['other']['gap'], 2)}.")
    print("\nTHE SAME TEST, DONE DIFFERENTLY")
    print_table(["Version", "Bad days", "From", "To", "Drops", "Answer"],
                [(v["name"], percent(v["bad"]["gap"], 2), percent(v["bad"]["low"], 2), percent(v["bad"]["high"], 2), percent(v["drop_gap"]), v["verdict"])
                 for v in result["versions"]])
    print("""
WHAT THIS CAN'T TELL YOU
- Two years hold only a few drops. This is a clue, not proof.
- The funds were picked today, so they are ones that did well enough to still be here.
- Dividends aren't counted, and "industry" is a guess from how a stock moved.""")
    print(NOTICE)


def main() -> None:
    parser = argparse.ArgumentParser(formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if todo := missing():
        sys.exit("\n".join(todo))
    if args.check:
        print("Everything is here. Run: python backtest.py")
        return
    with connect() as db:
        load_names(db)
        result, singles = run(db)
    for path, content in ((STOCKS, singles), (RESULT, result)):
        part = path.with_suffix(".part")
        part.write_text(json.dumps(content, default=str))
        part.replace(path)
    show(result)
    print("\nSaved. To see it in the app, run python app.py and open: Past test")


if __name__ == "__main__":
    main()
