"""Stage 4, step 1: collect documents that could explain why funds own a stock.

    python library.py SE MA          get the filings for these stocks
    python library.py --top 12       get them for the 12 most crowded stocks
    python library.py --letters      add the fund letters you put in the letters folder
    python library.py --list         see what is in the library

What it collects:
  From the company   its newest annual report and quarterly report (or its listing prospectus, if it is new).
  From the funds     Schedule 13D. A fund that owns over 5% and wants a say must file one and give its reasons.
  From you           fund letters, as PDF or text, named like: letters/Greenlight 2026-10-20.pdf

It needs Qdrant, the same one as in the vector-search-qdrant project, and keeps to its own collection.
"""
import argparse
import json
import os
import re
import sys
import textwrap
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import httpx

import figures
from common import DB, ROOT, open_all
from download import friendly_errors, web_client
from market import key

COLLECTION = "crowded_trades_chapters"  # separate from your notes
OLD_COLLECTION = "crowded_trades"  # from before reports were split into chapters
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
LETTERS = ROOT / "letters"
COMPANIES = DB.parent / "company_tickers.json"  # the SEC's list of companies, kept for a week
TICKERS = "https://www.sec.gov/files/company_tickers.json"
FILINGS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{document}"
ANNUAL = ("10-K", "20-F", "40-F")
QUARTERLY = ("10-Q",)
PROSPECTUS = ("424B4", "S-1", "F-1")
PASSAGE_LENGTH = 700  # characters, about as much as the model can read at once


class LibraryError(Exception):
    """The message is shown to the person asking."""


# ---------- reading documents

class PageText(HTMLParser):
    """The visible text of a web page, one block per line."""
    BLOCKS = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}
    HIDDEN = {"script", "style", "ix:header", "title"}
    EMPTY = {"br", "img", "hr", "input", "meta", "link", "col"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.hidden = [], []

    def handle_starttag(self, tag, attrs):
        style = (dict(attrs).get("style") or "").replace(" ", "").lower()
        if tag not in self.EMPTY and (self.hidden or tag in self.HIDDEN or "display:none" in style):
            self.hidden.append(tag)
        if tag in self.BLOCKS:
            self.parts.append("\n\n")
        elif tag == "td":
            self.parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        if tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag in self.hidden:
            while self.hidden.pop() != tag:
                pass
        if tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_text(html: str) -> str:
    page = PageText()
    page.feed(html)
    page.close()
    return "".join(page.parts)


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[\"“A-Z(])|\n\s*\n", text)
    return [" ".join(p.split()) for p in parts if p and p.strip()]


def is_prose(text: str) -> bool:
    """Leave out tables, page numbers and headings. They say little and confuse the search."""
    letters = sum(c.isalpha() or c.isspace() for c in text)
    return len(text.split()) >= 12 and letters / len(text) > 0.88


def passages(text: str) -> list[str]:
    """Group whole sentences into passages. Very long sentences are cut."""
    result, current = [], ""
    for sentence in sentences(text):
        for piece in textwrap.wrap(sentence, PASSAGE_LENGTH):
            if current and len(current) + len(piece) + 1 > PASSAGE_LENGTH:
                result.append(current)
                current = piece
            else:
                current = f"{current} {piece}".strip()
    if current:
        result.append(current)
    return list(dict.fromkeys(p for p in result if is_prose(p)))


# The parts of a report that are worth explaining. The rest is mostly accounting notes and legal text.
CHAPTERS = {
    "10-K": {"1": "business", "1A": "risks", "7": "results"},
    "20-F": {"3": "risks", "4": "business", "5": "results"},
    "10-Q": {"2": "results", "1A": "risks"},
}
HEADING = re.compile(r"^[ \t\xa0]*(?:part[ \xa0]+i+[,.\s\xa0]+)?item[\s\xa0]+(\d{1,2}[a-d]?)\b(?=[\s\xa0]*[.:\-–—]|[\s\xa0]*\n|[\s\xa0]+(?-i:[A-Z]))", re.I | re.M)
ACCOUNTING = re.compile(r"performance obligation|revenue is recognized|recognizes? revenue|ASC \d|ASU \d|Accounting Standards|critical accounting|fair value (measurement|hierarchy)|deferred tax|"
                        r"forward-looking statements|incorporated (herein )?by reference", re.I)


def chapters(text: str, form: str) -> dict[str, str]:
    """{chapter: its text}. Headings also appear in the table of contents and at the top of pages,
    so the longest stretch under each heading is taken."""
    wanted = CHAPTERS.get(form.removesuffix("/A"), {})
    marks = [(m.start(), m[1].upper()) for m in HEADING.finditer(text)]
    joined = [mark for i, mark in enumerate(marks) if not i or marks[i - 1][1] != mark[1]]  # "Item 1A (continued)"
    found: dict[str, str] = {}
    for (start, item), (end, _) in zip(joined, [*joined[1:], (len(text), "")]):
        name = wanted.get(item)
        if name and end - start > len(found.get(name, "")):
            found[name] = text[start:end]
    return {name: part for name, part in found.items() if len(part) > 1500}


def read_13d(xml: bytes) -> tuple[set[str], str]:
    """Who filed it (their CIKs), and the purpose they gave."""
    people, purpose = set(), []
    for item in ET.fromstring(xml).iter():
        name = item.tag.rsplit("}", 1)[-1]
        if name == "reportingPersonCIK" and item.text:
            people.add(item.text.strip().lstrip("0"))
        elif name == "transactionPurpose" and item.text:
            purpose.append(item.text)
    return people, "\n\n".join(purpose)


def read_letter(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        try:
            return "\n\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
        except Exception:
            raise LibraryError(f"{path.name} couldn't be read. It may be damaged or need a password.")
    return path.read_text(encoding="utf-8-sig", errors="replace")


# ---------- the collection in Qdrant

@lru_cache
def embedder():
    from fastembed import TextEmbedding
    return TextEmbedding(MODEL, cache_dir=str(DB.parent / "models"))  # about 90 MB, downloaded once


def embed(texts: list[str]) -> list[list[float]]:
    return [vector.tolist() for vector in embedder().embed(texts)]


@lru_cache
def qdrant():
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, PayloadSchemaType, VectorParams
    client = QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"), timeout=30)
    try:
        if client.collection_exists(OLD_COLLECTION):
            client.delete_collection(OLD_COLLECTION)  # every report is fetched again when you ask for it
        if not client.collection_exists(COLLECTION):
            client.create_collection(COLLECTION, vectors_config=VectorParams(size=384, distance=Distance.COSINE))
        for field in ("cusip", "kind", "document", "fund", "chapter"):
            client.create_payload_index(COLLECTION, field, PayloadSchemaType.KEYWORD, wait=True)
    except Exception:
        raise LibraryError("Qdrant isn't running. Open Docker Desktop, then in your vector-search-qdrant folder run: docker compose up -d qdrant")
    return client


def matching(**wanted):
    from qdrant_client.models import FieldCondition, Filter, MatchAny
    return Filter(must=[FieldCondition(key=k, match=MatchAny(any=v if isinstance(v, list) else [v])) for k, v in wanted.items()])


def remove(document: str) -> None:
    from qdrant_client.models import FilterSelector
    qdrant().delete(COLLECTION, points_selector=FilterSelector(filter=matching(document=document)), wait=True)


def add(details: dict, text: str) -> int:
    """Store one document. Adding it again replaces it. Of a company's report, only the useful chapters are kept."""
    from qdrant_client.models import PointStruct
    parts = chapters(text, details["form"]) if details["kind"] == "company" else {}
    labelled = [(name, p) for name, part in (parts or {"": text}).items() for p in passages(part) if not (parts and ACCOUNTING.search(p))]
    if not labelled:
        return 0
    found = [p for _, p in labelled]
    client, vectors = qdrant(), embed(found)
    remove(details["document"])
    points = [PointStruct(id=str(uuid5(NAMESPACE_URL, f"{details['document']}#{i}")), vector=v, payload={**details, "text": t, "chapter": name or None, "order": i})
              for i, ((name, t), v) in enumerate(zip(labelled, vectors))]
    for start in range(0, len(points), 200):
        client.upsert(COLLECTION, points=points[start:start + 200], wait=True)
    return len(points)


def has(document: str) -> bool:
    return qdrant().count(COLLECTION, count_filter=matching(document=document), exact=True).count > 0


def ready() -> dict[str, int]:
    """Which stocks have documents: {cusip: passages}."""
    return {hit.value: hit.count for hit in qdrant().facet(COLLECTION, key="cusip", limit=1000).hits}


def search(question: str, limit: int, **wanted) -> list[dict]:
    points = qdrant().query_points(COLLECTION, query=embed([question])[0], query_filter=matching(**wanted), limit=limit).points
    return [p.payload for p in points]


def everything(**wanted) -> list[dict]:
    found, offset = [], None
    while True:
        points, offset = qdrant().scroll(COLLECTION, scroll_filter=matching(**wanted) if wanted else None, limit=500, offset=offset)
        found += [p.payload for p in points]
        if offset is None:
            return sorted(found, key=lambda p: (p["document"], p["order"]))


def documents(**wanted) -> list[dict]:
    """One line per document, newest first."""
    found = {}
    for p in everything(**wanted):
        row = found.setdefault(p["document"], {k: p.get(k) for k in ("document", "kind", "form", "filed", "url", "fund", "cusip", "company")} | {"passages": 0})
        row["passages"] += 1
    return sorted(found.values(), key=lambda d: d["filed"], reverse=True)


# ---------- collecting

class Sec:
    """Asks the SEC politely: one request at a time, a few per second."""

    def __init__(self, web: httpx.Client):
        self.web = web

    def get(self, link: str) -> httpx.Response:
        time.sleep(0.2)
        response = self.web.get(link)
        response.raise_for_status()
        return response

    @lru_cache
    def companies(self) -> dict[str, tuple[int, str, str]]:
        if not COMPANIES.exists() or time.time() - COMPANIES.stat().st_mtime > 7 * 86400:
            answer = self.get(TICKERS).json()
            COMPANIES.parent.mkdir(parents=True, exist_ok=True)
            COMPANIES.write_text(json.dumps(answer))
        return read_companies()


def read_companies() -> dict[str, tuple[int, str, str]]:
    """{ticker without dots: (CIK, name, ticker)}, or nothing if the list was never downloaded."""
    if not COMPANIES.exists():
        return {}
    return {key(c["ticker"].upper()): (c["cik_str"], c["title"], c["ticker"].upper()) for c in json.loads(COMPANIES.read_text()).values()}


def recent_filings(answer: dict) -> list[dict]:
    """The SEC sends one long list per column. Turn that into one row per filing, newest first."""
    columns = answer["filings"]["recent"]
    names = ("accessionNumber", "filingDate", "form", "primaryDocument")
    return [dict(zip(names, row)) for row in zip(*(columns[name] for name in names))]


def company_reports(filings: list[dict]) -> list[dict]:
    def newest(forms):
        return next((f for f in filings if f["form"] in forms and f["primaryDocument"]), None)

    annual, quarterly = newest(ANNUAL), newest(QUARTERLY)
    main = annual or newest(PROSPECTUS)
    # A quarterly report only adds something if it came after the annual one.
    return [f for f in (main, quarterly) if f and (f is main or not main or f["filingDate"] > main["filingDate"])]


def collect(sec: Sec, cusip: str | None, ticker: str, owners: dict[str, str]) -> list[str]:
    """Get one stock's documents. owners: {CIK: fund}. Returns a line to print for each document.

    A company that none of the funds own has no CUSIP here, so it is filed under its CIK."""
    company = sec.companies().get(key(ticker))
    if not company:
        return [f"{ticker}: the SEC lists no company for this ticker"]
    cik, name, _ = company
    cusip = cusip or f"CIK{cik}"
    filings = recent_filings(sec.get(FILINGS.format(cik=cik)).json())
    shared = {"cusip": cusip, "ticker": ticker, "company": name}
    lines = []

    def link(filing: dict, document: str) -> str:
        return ARCHIVE.format(cik=cik, folder=filing["accessionNumber"].replace("-", ""), document=document)

    try:
        facts = sec.get(figures.FACTS.format(cik=cik)).json()
    except httpx.HTTPStatusError as error:
        if error.response.status_code != 404:  # some companies have no figures in this form
            raise
        facts = None
    if found := figures.save(cusip, facts, cik):
        lines.append(f"{ticker}: sales and profit up to {(found['quarter'] or found['years'][-1])['end']}")

    reports = company_reports(filings)
    for filing in reports:
        label = f"{ticker}: {filing['form']} filed {filing['filingDate']}"
        if has(filing["accessionNumber"]):
            lines.append(f"{label}, already here")
            continue
        url = link(filing, filing["primaryDocument"])
        count = add({**shared, "kind": "company", "document": filing["accessionNumber"], "form": filing["form"],
                     "filed": filing["filingDate"], "url": url, "fund": None}, html_text(sec.get(url).text))
        lines.append(f"{label}, {count} passages" if count else f"{label}, no readable text")
    for old in {d["document"] for d in documents(kind="company", cusip=cusip)} - {f["accessionNumber"] for f in reports}:
        remove(old)  # replaced by a newer report

    oldest = str(date.today() - timedelta(days=730))
    by_fund: dict[str, list] = {}
    for filing in [f for f in filings if f["form"] in ("SCHEDULE 13D", "SCHEDULE 13D/A") and f["filingDate"] >= oldest][:20]:
        # The listed document is a styled copy. The data itself sits one folder up.
        people, purpose = read_13d(sec.get(link(filing, filing["primaryDocument"].rsplit("/", 1)[-1])).content)
        if purpose:
            for fund in {owners[p] for p in people if p in owners}:
                by_fund.setdefault(fund, []).append((filing, purpose))
    for fund, found in by_fund.items():
        # The first one usually says why it bought, and the newest ones what it wants now.
        for filing, purpose in found if len(found) <= 3 else [*found[:2], found[-1]]:
            count = add({**shared, "kind": "fund", "document": f"{filing['accessionNumber']} {fund}", "form": filing["form"],
                         "filed": filing["filingDate"], "url": link(filing, filing["primaryDocument"]), "fund": fund}, purpose)
            if count:
                lines.append(f"{ticker}: {fund} explained its purpose on {filing['filingDate']}, {count} passages")
    return lines


def add_letters(funds: list[str]) -> list[str]:
    LETTERS.mkdir(exist_ok=True)
    files = sorted(p for p in LETTERS.iterdir() if p.suffix.lower() in (".pdf", ".txt", ".md") and p.name.lower() != "readme.md")
    if not files:
        return [f"No letters yet. Put them in {LETTERS.name}/ with names like: Greenlight 2026-10-20.pdf"]
    lines = []
    for path in files:
        name = re.fullmatch(r"(.+?)[ _-]+(\d{4}-\d{2}-\d{2})", path.stem)
        fund = name and [f for f in funds if name[1].replace("_", " ").lower() in f.lower()]
        if not fund or len(fund) != 1:
            lines.append(f"{path.name}: skipped. Name it with one fund from funds.csv and the letter's date, like: Greenlight 2026-10-20.pdf")
            continue
        try:
            count = add({"kind": "letter", "document": f"letter {path.name}", "form": "Letter", "filed": name[2], "url": None,
                         "fund": fund[0], "cusip": None, "ticker": None, "company": None, "file": path.name}, read_letter(path))
            lines.append(f"{path.name}: {count} passages" if count else f"{path.name}: no text found. Scanned pages are pictures, so they can't be searched")
        except LibraryError as error:
            lines.append(str(error))
    return lines


def main() -> None:
    from crowd import quarters

    parser = argparse.ArgumentParser(formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__)
    parser.add_argument("tickers", nargs="*")
    parser.add_argument("--top", type=int, default=0, help="also the N most crowded stocks")
    parser.add_argument("--letters", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if not (args.tickers or args.top or args.letters or args.list):
        parser.print_help()
        return

    db = open_all()
    try:
        qdrant()
        if args.letters:
            print("\n".join(add_letters([f for f, in db.execute("SELECT fund FROM funds").fetchall()])))
        if args.tickers or args.top:
            quarter, before = quarters(db, None, date.max)
            stocks = db.execute("""SELECT cusip, ticker FROM crowding(?, ?, ?, false, 0.2, 3) WHERE place IS NOT NULL ORDER BY place, cusip""",
                                [quarter, before or date.min, date.max]).fetchall()
            wanted = {key(t.upper()) for t in args.tickers}
            chosen = [s for i, s in enumerate(stocks) if i < args.top or key(s[1]) in wanted]
            for other in sorted(wanted - {key(s[1]) for s in chosen}):  # not ranked, or not owned at all
                held = db.execute("""SELECT t.cusip FROM market.tickers t JOIN share_holdings h USING (cusip)
                    WHERE t.quarter = ? AND h.period = ? AND t.key = ? LIMIT 1""", [quarter, quarter, other]).fetchone()
                chosen.append((held and held[0], other))
            with web_client() as web, friendly_errors():
                sec = Sec(web)
                for cusip, ticker in chosen:
                    owners = dict(db.execute("SELECT DISTINCT cik, fund FROM share_holdings WHERE period = ? AND cusip = ?", [quarter, cusip]).fetchall())
                    print("\n".join(collect(sec, cusip, ticker, owners)), flush=True)
        if args.list:
            for d in documents():
                print(f"{d['filed']}  {d['form']:<15} {d['company'] or '':<32.32} {d['fund'] or '':<26} {d['passages']:>5} passages")
    except LibraryError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
