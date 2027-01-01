"""See the crowding results in your browser.

    python app.py        then open http://localhost:8010

It reads the databases once, when it starts. After running build.py or market.py, start it again.
"""
import json
import os
import threading
import webbrowser
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import backtest
import explain
import figures
import library
import prices
from common import ROOT, open_all
from crowd import quarters
from download import friendly_errors, web_client
from game import Assumptions, Owner, full_game, shock, summary
from market import key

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

    # Everything the funds own, by ticker. Ranked stocks win if two share a ticker.
    held: dict[str, dict] = {}
    for stock in stocks:
        held.setdefault(key(stock["ticker"] or ""), {"id": stock["cusip"], "ticker": stock["ticker"], "name": stock["name"], "place": stock["place"], "funds": stock["funds"]})
    for cusip, ticker, name in db.execute("SELECT cusip, ticker, name FROM market.tickers WHERE quarter = ? ORDER BY cusip", [quarter]).fetchall():
        if count := sum(bool(o["shares"]) for o in owners.get(cusip, [])):
            held.setdefault(key(ticker), {"id": cusip, "ticker": ticker, "name": name, "place": None, "funds": count})
    held.pop("", None)
    # The newest closing price we have: from save_prices.py, or else from the quarter's last trading day.
    closes = {k: (close, day) for k, close, day in db.execute(
        "SELECT key, arg_max(close, day), max(day) FROM market.daily_volume WHERE quarter = ? GROUP BY key", [quarter]).fetchall()} | prices.latest()
    db.close()
    return {
        "board": {"quarter": quarter, "previous": before, "min_funds": MIN_FUNDS, "pace": PACE, "left_out": left_out, "funds": funds, "stocks": stocks},
        "held": held, "rough": prices.rough_months(), "closes": closes, "owners": owners, "options": options, "holdings": holdings, "filings": filings,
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


ROUGH = 2  # without saved prices, a rough market is assumed to move this many times as much


def moves(stock: dict) -> dict:
    """How much the stock moves on a normal day, in the quarter's last month and in a rough one."""
    calm, real = stock["daily_move"], data["rough"].get(key(stock["ticker"] or ""))
    if real:
        return {"calm": calm, "rough": max(real[0], calm), "first": real[1], "last": real[2]}
    return {"calm": calm, "rough": calm * ROUGH, "first": None, "last": None}


def price(stock: dict) -> dict | None:
    close = data["closes"].get(key(stock["ticker"] or ""))
    return close and {"close": close[0], "day": close[1]}


@app.get("/api/game/{cusip}")
def game(cusip: str, rules: Annotated[Assumptions, Depends(assumptions)], focused: bool = False, market: Literal["calm", "rough"] = "calm",
         start: Annotated[list[str] | None, Query()] = None) -> dict:
    stock = data["stocks"].get(cusip)
    owners = stock and players(cusip, focused)
    if not owners or not stock["daily_move"]:
        raise HTTPException(404, "There isn't enough data to play this one.")
    first = {max(owners, key=lambda o: (o.shares, o.fund)).fund} if start is None else set(start)
    return {"cusip": cusip, "cost": rules.cost, "moves": moves(stock), "price": price(stock), **full_game(owners, first, stock["adv"], moves(stock)[market], rules)}


@app.get("/api/shock/{cusip}")
def bad_news(cusip: str, rules: Annotated[Assumptions, Depends(assumptions)], focused: bool = False,
             news: Annotated[float, Query(ge=0, le=90)] = 10, limit: Annotated[float, Query(ge=1, le=90)] = 15) -> dict:
    """Bad news makes the price fall. Which funds are forced to sell, and how much do they add? Days like that are rough ones."""
    stock = data["stocks"].get(cusip)
    owners = stock and players(cusip, focused)
    if not owners or not stock["daily_move"]:
        raise HTTPException(404, "There isn't enough data to play this one.")
    return {"cusip": cusip, "moves": moves(stock), "price": price(stock), "history": prices.worst_days(key(stock["ticker"] or "")),
            **shock(owners, stock["adv"], moves(stock)["rough"], rules, news / 100, limit / 100)}


@app.get("/api/backtest")
def past_test() -> dict:
    """The saved result of python backtest.py, or what is still missing."""
    if backtest.RESULT.exists():
        return {"result": json.loads(backtest.RESULT.read_text()), "missing": []}
    return {"result": None, "missing": backtest.missing()}


@app.get("/api/backtest/{ticker}")
def past_of_one(ticker: str) -> dict:
    """What one stock did in each drop."""
    if not backtest.STOCKS.exists():
        return {"stock": None, "problem": "Run this once in Terminal, then try again: python backtest.py"}
    made = backtest.STOCKS.stat().st_mtime
    if data.get("singles_made") != made:
        data["singles"], data["singles_made"] = json.loads(backtest.STOCKS.read_text()), made
    stock = data["singles"].get(key(ticker.upper()))
    return {"stock": stock, "problem": None if stock else f"{ticker.upper()} isn't in the test. None of your funds owned it when a drop began, or it was very small."}


@app.get("/api/games")
def games(rules: Annotated[Assumptions, Depends(assumptions)], focused: bool = False, market: Literal["calm", "rough"] = "calm") -> list[dict]:
    """The 50 most crowded stocks, easiest to tip first."""
    def place(stock: dict) -> int | None:
        return (stock["focused"] and stock["focused"]["place"]) if focused else stock["place"]

    ranked = sorted((s for s in data["board"]["stocks"] if place(s) and s["daily_move"]), key=place)[:50]
    found = []
    for stock in ranked:
        owners = players(stock["cusip"], focused)
        found.append({"cusip": stock["cusip"], "owners": len(owners), **summary(owners, stock["adv"], moves(stock)[market], rules)})
    return sorted(found, key=lambda g: (g["tip"] is None, g["tip"] or 0, -g["full_drop"]))


# Look up one company, crowded or not. The AI writes words only, and explain.py checks every sentence first.
answers: dict[tuple, list[dict]] = {}
collecting = threading.Lock()
NEEDS_EMAIL = "needs email"


def listed() -> dict[str, tuple[int, str, str]]:
    """Every company on the SEC's list, once it has been downloaded."""
    if not data.get("listed"):
        data["listed"] = library.read_companies()
    return data["listed"]


def find(ticker: str) -> dict:
    """What we know about a ticker. "id" is where its documents are kept in the library."""
    wanted = key(ticker.upper())
    if held := data["held"].get(wanted):
        return held
    if company := listed().get(wanted):
        cik, name, symbol = company
        return {"id": f"CIK{cik}", "ticker": symbol, "name": name, "place": None, "funds": 0}
    raise HTTPException(404, "No company with that ticker was found.")


def with_sec(job) -> str | None:
    """Do a job that needs the SEC. Returns what went wrong, if anything."""
    if "@" not in os.getenv("SEC_EMAIL", ""):
        return NEEDS_EMAIL
    try:
        with collecting, web_client() as web, friendly_errors():
            job(library.Sec(web))
    except SystemExit as stopped:
        return str(stopped.code).strip()
    except explain.PROBLEMS as problem:
        return explain.message(problem)
    return None


class Email(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[A-Za-z]+$", max_length=200)


@app.post("/api/email")
def set_email(body: Email) -> dict:
    """Kept in memory until the app stops. Only the SEC receives it."""
    os.environ["SEC_EMAIL"] = body.email
    return {"problem": with_sec(lambda sec: sec.companies())}


@app.get("/api/search")
def search(q: Annotated[str, Query(max_length=60)]) -> dict:
    """Up to 8 companies: a matching ticker first, then names. Stocks the funds own come before the others."""
    text, wanted = q.strip().lower(), key(q.strip().upper())
    everyone = {**{k: {"ticker": t, "name": n, "place": None, "funds": 0} for k, (_, n, t) in listed().items()}, **data["held"]}
    found = []
    for symbol, company in everyone.items():
        name = company["name"].lower()
        match = (0 if wanted and symbol == wanted else 1 if name.startswith(text) else 2 if wanted and symbol.startswith(wanted) else 3 if f" {text}" in name else None)
        if text and match is not None:
            found.append((match, -company["funds"], len(name), symbol, company))
    return {"found": [f[-1] for f in sorted(found, key=lambda f: f[:4])[:8]], "everywhere": bool(listed())}


@app.get("/api/library")
def in_library() -> dict:
    """The companies that can be explained right away."""
    try:
        ready = library.ready()
    except explain.PROBLEMS as problem:
        return {"companies": [], "problem": explain.message(problem)}
    known = {c["id"]: c for c in data["held"].values()}
    for cik, name, symbol in listed().values():
        known.setdefault(f"CIK{cik}", {"ticker": symbol, "name": name, "place": None, "funds": 0})
    return {"companies": sorted((known[i] for i in ready if i in known), key=lambda c: (c["place"] is None, c["place"] or 0, c["name"])), "problem": None}


@app.get("/api/company/{ticker}")
def company(ticker: str) -> dict:
    found = find(ticker)
    owners = [{"fund": o["fund"], "weight": o["weight"], "filed": o["last_filed"]} for o in data["owners"].get(found["id"], []) if o["shares"]]
    try:
        documents = [{k: d[k] for k in ("form", "filed", "fund", "url")} for d in library.documents(cusip=found["id"])]
        return {**found, "owners": owners, "documents": documents, "figures": figures.load(found["id"]), "model": explain.model(), "problem": None}
    except explain.PROBLEMS as problem:
        return {**found, "owners": owners, "documents": [], "figures": figures.load(found["id"]), "model": None, "problem": explain.message(problem)}


@app.post("/api/company/{ticker}/documents")
def get_documents(ticker: str) -> dict:
    """Get a company's newest filings from the SEC. Runs only when the person asks."""
    found = find(ticker)
    ciks = {fund["cik"]: name for name, fund in data["funds"].items()}
    holding = {o["fund"] for o in data["owners"].get(found["id"], []) if o["shares"]}
    cusip = None if found["id"].startswith("CIK") else found["id"]
    problem = with_sec(lambda sec: library.collect(sec, cusip, found["ticker"], {cik: name for cik, name in ciks.items() if name in holding}))
    if not problem and not company(ticker)["documents"]:
        problem = "The SEC has no yearly or quarterly report for this one. It may be a fund, or a foreign company that doesn't file them."
    return {"problem": problem}


@app.get("/api/why/{ticker}")
def why(ticker: str) -> StreamingResponse:
    """One line of JSON for each finished section."""
    found = find(ticker)

    def sections():
        try:
            owners = [o["fund"] for o in data["owners"].get(found["id"], []) if o["shares"]]
            letters = [d["document"] for d in library.documents(kind="letter")]
            known = (found["id"], explain.model(), *sorted(d["document"] for d in library.documents(cusip=found["id"])), *sorted(letters))
            if known not in answers:  # asking the AI takes a while, so each answer is kept until the library changes
                parts = []
                for part in explain.explain(found["id"], found["ticker"], owners):
                    parts.append(part)
                    yield json.dumps(part) + "\n"
                answers[known] = parts
            else:
                yield from (json.dumps(part) + "\n" for part in answers[known])
        except explain.PROBLEMS as problem:
            yield json.dumps({"problem": explain.message(problem)}) + "\n"

    return StreamingResponse(sections(), media_type="application/x-ndjson", headers={"Content-Encoding": "identity"})


class Pages(StaticFiles):
    """The web app. The browser must ask for a newer version each time, or it keeps showing the old one after an update."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/", Pages(directory=ROOT / "web" / "dist", html=True))

if __name__ == "__main__":
    threading.Timer(2.5, webbrowser.open, [f"http://localhost:{PORT}"]).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
