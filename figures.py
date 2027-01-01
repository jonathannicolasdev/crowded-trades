"""A company's own sales and profit, as it reported them to the SEC. Code reads these numbers, never the AI."""
import json
from datetime import date, timedelta
from pathlib import Path

from common import DB

FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FOLDER = DB.parent / "figures"
# Companies use different labels for the same thing. The first one that reaches the newest year is used for every year,
# so that a change of label never looks like growth.
SALES = ("Revenues", "RevenuesNetOfInterestExpense", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
         "SalesRevenueNet", "Revenue", "RevenueFromContractsWithCustomers")
# Other papers, such as the yearly letter to shareholders, repeat the numbers but round them.
REPORTS = ("10-K", "10-Q", "20-F", "40-F", "6-K", "8-K", "10-KT")
PROFIT = ("NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss")


def periods(facts: dict, labels: tuple[str, ...], shortest: int, longest: int) -> tuple[str | None, dict[date, dict]]:
    """(currency, {last day: newest report of it}) for periods of that many days."""
    best: tuple = (None, {})
    for label in labels:
        for book in ("us-gaap", "ifrs-full"):
            units = facts.get("facts", {}).get(book, {}).get(label, {}).get("units", {})
            unit = "USD" if "USD" in units else next((u for u in units if len(u) == 3), None)
            found: dict[date, dict] = {}
            for row in units.get(unit, []):
                if "start" not in row or row["form"].removesuffix("/A") not in REPORTS:
                    continue
                end = date.fromisoformat(row["end"])
                if shortest <= (end - date.fromisoformat(row["start"])).days <= longest and row["filed"] >= found.get(end, {"filed": ""})["filed"]:
                    found[end] = {"value": row["val"], "filed": row["filed"], "accession": row["accn"], "form": row["form"]}
            if found and (not best[1] or max(found) > max(best[1])):
                best = (unit, found)
    return best


def near(rows: dict[date, dict], day: date) -> dict | None:
    """The same period one year earlier. Some companies end a quarter on a Saturday, so the day can shift a little."""
    return next((rows[d] for d in (day + timedelta(n) for n in sorted(range(-10, 11), key=abs)) if d in rows), None)


def summarise(facts: dict) -> dict | None:
    """Up to 4 years of sales and profit, and the newest quarter next to the same one a year earlier."""
    currency, sales = periods(facts, SALES, 350, 380)
    if not sales:
        return None
    profit_currency, profit = periods(facts, PROFIT, 350, 380)
    if profit_currency != currency:
        profit = {}

    def line(end: date, all_sales: dict, all_profit: dict) -> dict:
        now, before, kept = all_sales[end], near(all_sales, end - timedelta(365)), near(all_profit, end)
        return {"end": end, "sales": now["value"], "filed": now["filed"], "accession": now["accession"], "form": now["form"],
                "growth": now["value"] / before["value"] - 1 if before and before["value"] > 0 else None,
                "before": before and before["value"], "profit": kept and kept["value"],
                "margin": kept["value"] / now["value"] if kept and now["value"] > 0 and abs(kept["value"]) <= now["value"] else None}

    years = [line(end, sales, profit) for end in sorted(sales)[-4:]]
    quarter_currency, quarter_sales = periods(facts, SALES, 80, 100)
    quarter_profit_currency, quarter_profit = periods(facts, PROFIT, 80, 100)
    quarter = None
    if quarter_currency == currency and max(quarter_sales) > years[-1]["end"]:
        quarter = line(max(quarter_sales), quarter_sales, quarter_profit if quarter_profit_currency == currency else {})
    return {"currency": currency, "years": years, "quarter": quarter}


def save(place: str, facts: dict | None, cik: int) -> dict | None:
    found = facts and summarise(facts)
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / f"{place}.json"
    if not found:
        path.unlink(missing_ok=True)
        return None
    path.write_text(json.dumps(found | {"cik": cik}, default=str))
    return load(place)


def load(place: str) -> dict | None:
    path = FOLDER / f"{place}.json"
    if not path.exists():
        return None
    found = json.loads(path.read_text())
    for row in [*found["years"], found["quarter"]]:
        if row:
            row["sales_text"] = amount(row["sales"], found["currency"])
            row["profit_text"] = None if row["profit"] is None else amount(row["profit"], found["currency"])
            row["url"] = f"https://www.sec.gov/Archives/edgar/data/{found['cik']}/{row['accession'].replace('-', '')}/{row['accession']}-index.htm"
    return found | {"words": in_words(found)}


def amount(value: float, currency: str) -> str:
    sign, size = "−" if value < 0 else "", abs(value)
    number = f"{size / 1e9:,.{0 if size >= 1e12 else 1}f} billion" if size >= 1e9 else f"{size / 1e6:.0f} million"
    return f"{sign}${number}" if currency == "USD" else f"{sign}{number} {currency}"


def month(day: str | date) -> str:
    return f"{date.fromisoformat(str(day)):%B %Y}"


def in_words(found: dict) -> list[str]:
    """The same numbers as sentences. The text is fixed and only the numbers change."""
    last, currency = found["years"][-1], found["currency"]
    lines = [f"In the year to {month(last['end'])}, it sold {amount(last['sales'], currency)}"
             + ("." if last["growth"] is None else f", {abs(last['growth']):.0%} {'more' if last['growth'] >= 0 else 'less'} than the year before.")]
    if last["margin"] is not None:
        sign = "$" if currency == "USD" else ""
        part = f"{sign}{abs(last['margin']) * 100:.0f} of every {sign}100 it sold"
        lines.append(f"It kept about {part} as profit." if last["profit"] >= 0 else f"It made a loss of about {part}.")
    if (q := found["quarter"]) and q["growth"] is not None:
        lines.append(f"In the newest quarter, to {month(q['end'])}, sales were {abs(q['growth']):.0%} {'higher' if q['growth'] >= 0 else 'lower'} than a year earlier.")
    return lines
