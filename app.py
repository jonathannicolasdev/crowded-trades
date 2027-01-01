"""See the crowding results in your browser.

    python app.py        then open http://localhost:8010

It reads the databases once, when it starts. After running build.py or market.py, start it again.
"""
import json
import threading
import webbrowser
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

import explain
import library
from common import ROOT, open_all
from crowd import quarters
from game import Assumptions, Owner, full_game, summary

PORT = 8010
MIN_FUNDS = 3
TODAY = date.max  # every filing we have


def rows(db, sql: str, values: list) -> list[dict]:
    result = db.execute(sql, values)
    names = [column[0] for column in result.description]
    return [dict(zip(names, row)) for row in result.fetchall()]


PACE = 0.2  # how much of a day's trading the funds can be. The page can change it
RANKING = """
    SELECT cusip, ticker, issuer AS name, funds, funds_change, avg_weight, value_usd, shares, adv, daily_move,
           shares_change, maybe_split, last_filed, days_to_sell, score, place
    FROM crowding(?, ?, ?, ?, ?, ?) WHERE place IS NOT NULL ORDER BY place, value_usd DESC, cusip"""


def load() -> dict:
    db = open_all()
    quarter, before = quarters(db, None, TODAY)
    inputs = [quarter, before or date.min, TODAY]

    stocks = rows(db, RANKING, [*inputs, False, PACE, MIN_FUNDS])
    focused = {row["cusip"]: row for row in rows(db, RANKING, [*inputs, True, PACE, MIN_FUNDS])}
    owners: dict[str, list] = {}
    for row in rows(db, """SELECT p.*, h.accessions FROM positions_in(?, ?, ?, false) p
            LEFT JOIN holdings_as_of(?) h ON h.fund = p.fund AND h.cusip = p.cusip AND h.kind = 'SHARES' AND h.period = ?
            ORDER BY p.weight DESC NULLS LAST, p.fund""", [*inputs, TODAY, quarter]):
        # "new" and "sold" need both reports. Otherwise we can't know.
        row["status"] = ("held" if row["shares"] and row["shares_before"] else
                         "sold" if not row["shares"] else "new" if row["comparable"] else "unknown")
        owners.setdefault(row.pop("cusip"), []).append(row)
    for stock in stocks:
        mine = owners.get(stock["cusip"], [])
        stock["cells"] = {o["fund"]: [o["weight"], o["status"]] for o in mine if o["shares"] or o["comparable"]}
        stock["joined"] = sum(o["status"] == "new" for o in mine)
        stock["left"] = sum(o["status"] == "sold" and o["comparable"] for o in mine)
        other = focused.get(stock["cusip"])
        stock["focused"] = other and {key: other[key] for key in
                                      ("place", "score", "funds", "funds_change", "avg_weight", "value_usd", "shares", "days_to_sell", "shares_change", "maybe_split")}

    left_out = [row["name"] for row in rows(db, """SELECT coalesce(ticker, issuer) AS name FROM crowding(?, ?, ?, ?, ?, ?)
        WHERE place IS NULL ORDER BY value_usd DESC""", [*inputs, False, PACE, MIN_FUNDS])]

    options: dict[str, list] = {}
    for row in rows(db, """SELECT cusip, fund, kind, amount, value_usd, last_filed FROM holdings_as_of(?)
            WHERE period = ? AND kind IN ('PUT', 'CALL') ORDER BY value_usd DESC""", [TODAY, quarter]):
        options.setdefault(row.pop("cusip"), []).append(row)

    funds = rows(db, """
        SELECT f.fund, f.style, f.cik, max(h.last_filed) AS filed,
               count(*) FILTER (h.kind = 'SHARES') AS positions,
               coalesce(sum(h.value_usd) FILTER (h.kind = 'SHARES'), 0)::BIGINT AS shares_value,
               coalesce(sum(h.value_usd) FILTER (h.kind = 'CALL'), 0)::BIGINT AS calls_value,
               coalesce(sum(h.value_usd) FILTER (h.kind = 'PUT'), 0)::BIGINT AS puts_value
        FROM funds f JOIN holdings_as_of(?) h USING (cik) WHERE h.period = ?
        GROUP BY f.fund, f.style, f.cik ORDER BY f.fund""", [TODAY, quarter])
    holdings: dict[str, list] = {}
    for row in rows(db, """
            SELECT fund, cusip, kind, issuer AS name, title, amount, value_usd, last_filed, t.ticker,
                   CASE WHEN kind = 'SHARES' THEN value_usd / sum(value_usd) OVER (PARTITION BY fund, kind) END AS weight
            FROM holdings_as_of(?) LEFT JOIN (SELECT cusip, ticker FROM market.tickers WHERE quarter = ?) t USING (cusip)
            WHERE period = ? QUALIFY row_number() OVER (PARTITION BY fund, kind ORDER BY value_usd DESC, cusip) <= 25
            ORDER BY fund, value_usd DESC""", [TODAY, quarter, quarter]):
        holdings.setdefault(row.pop("fund"), []).append(row)
    filings: dict[str, list] = {}
    for row in rows(db, """SELECT fund, cik, filing_date, role, status, accession, hides_positions
            FROM filings_as_of(?) JOIN funds USING (cik) WHERE period = ? ORDER BY filing_date""", [TODAY, quarter]):
        filings.setdefault(row.pop("fund"), []).append(row)

    # How much of each fund sits in the 50 most crowded stocks.
    top = {stock["cusip"] for stock in stocks if stock["place"] <= 50}
    for fund in funds:
        fund["in_top50"] = sum(o["weight"] or 0 for c in top for o in owners.get(c, []) if o["fund"] == fund["fund"])
    db.close()
    return {
        "board": {"quarter": quarter, "previous": before, "min_funds": MIN_FUNDS, "pace": PACE, "left_out": left_out, "funds": funds, "stocks": stocks},
        "owners": owners, "options": options, "holdings": holdings, "filings": filings,
        "stocks": {stock["cusip"]: stock for stock in stocks}, "funds": {fund["fund"]: fund for fund in funds},
    }


data: dict = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    data.update(load())
    print(f"\nReady: http://localhost:{PORT}   (press Ctrl + C to stop)\n", flush=True)
    yield


app = FastAPI(title="Crowded trades", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.get("/api/board")
def board() -> dict:
    return data["board"]


@app.get("/api/stocks/{cusip}")
def stock(cusip: str) -> dict:
    if cusip not in data["stocks"]:
        raise HTTPException(404, "That stock isn't in the ranking.")
    ciks = {name: fund["cik"] for name, fund in data["funds"].items()}
    return {"owners": [{**o, "cik": ciks.get(o["fund"])} for o in data["owners"][cusip]], "options": data["options"].get(cusip, [])}


@app.get("/api/funds/{name}")
def fund(name: str) -> dict:
    if name not in data["funds"]:
        raise HTTPException(404, "That fund isn't loaded.")
    return {"holdings": data["holdings"].get(name, []), "filings": data["filings"].get(name, [])}


# The exit game. The rules are in game.py, so the page never does this math itself.
def assumptions(gain: Annotated[float, Query(ge=0, le=100)] = 3, cost: Annotated[float, Query(ge=0, le=100)] = 0.5,
                strength: Annotated[float, Query(gt=0, le=10)] = 1, spread: Annotated[float, Query(ge=0, le=100)] = 50) -> Assumptions:
    return Assumptions(gain / 100, cost / 100, strength, spread / 100)


def players(cusip: str, focused: bool) -> list[Owner]:
    return [Owner(o["fund"], o["shares"], o["weight"]) for o in data["owners"][cusip]
            if o["shares"] and not (focused and o["style"] in ("multi-manager", "quant"))]


@app.get("/api/game/{cusip}")
def game(cusip: str, rules: Annotated[Assumptions, Depends(assumptions)], focused: bool = False,
         start: Annotated[list[str] | None, Query()] = None) -> dict:
    stock = data["stocks"].get(cusip)
    owners = stock and players(cusip, focused)
    if not owners or not stock["daily_move"]:
        raise HTTPException(404, "There isn't enough data to play this one.")
    first = {max(owners, key=lambda o: (o.shares, o.fund)).fund} if start is None else set(start)
    return {"cusip": cusip, "cost": rules.cost, **full_game(owners, first, stock["adv"], stock["daily_move"], rules)}


@app.get("/api/games")
def games(rules: Annotated[Assumptions, Depends(assumptions)], focused: bool = False) -> list[dict]:
    """The 50 most crowded stocks, easiest to tip first."""
    def place(stock: dict) -> int | None:
        return (stock["focused"] and stock["focused"]["place"]) if focused else stock["place"]

    ranked = sorted((s for s in data["board"]["stocks"] if place(s) and s["daily_move"]), key=place)[:50]
    found = []
    for stock in ranked:
        owners = players(stock["cusip"], focused)
        found.append({"cusip": stock["cusip"], "owners": len(owners), **summary(owners, stock["adv"], stock["daily_move"], rules)})
    return sorted(found, key=lambda g: (g["tip"] is None, g["tip"] or 0, -g["full_drop"]))


# Why they own it. The AI writes words only, and explain.py checks every sentence first.
answers: dict[tuple, list[dict]] = {}


@app.get("/api/why")
def why_ready() -> dict:
    """Which stocks the library can explain."""
    try:
        return {"ready": library.ready(), "problem": None, "model": explain.AI_MODEL}
    except explain.PROBLEMS as problem:
        return {"ready": {}, "problem": explain.message(problem), "model": explain.AI_MODEL}


@app.get("/api/why/{cusip}")
def why(cusip: str) -> StreamingResponse:
    """One line of JSON for each finished section."""
    stock = data["stocks"].get(cusip)
    if not stock:
        raise HTTPException(404, "That stock isn't in the ranking.")

    def sections():
        try:
            owners = [o["fund"] for o in data["owners"][cusip] if o["shares"]]
            letters = [d["document"] for d in library.documents(kind="letter")]
            known = (cusip, *sorted(d["document"] for d in library.documents(cusip=cusip)), *sorted(letters))
            if known not in answers:  # asking the AI takes a while, so each answer is kept until the library changes
                parts = []
                for part in explain.explain(cusip, stock["ticker"] or stock["name"], owners):
                    parts.append(part)
                    yield json.dumps(part) + "\n"
                answers[known] = parts
            else:
                yield from (json.dumps(part) + "\n" for part in answers[known])
        except explain.PROBLEMS as problem:
            yield json.dumps({"problem": explain.message(problem)}) + "\n"

    return StreamingResponse(sections(), media_type="application/x-ndjson", headers={"Content-Encoding": "identity"})


app.mount("/", StaticFiles(directory=ROOT / "web" / "dist", html=True))

if __name__ == "__main__":
    threading.Timer(2.5, webbrowser.open, [f"http://localhost:{PORT}"]).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
