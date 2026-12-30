"""Stage 2, step 2: check the market data before you trust the ranking.

    python check_crowding.py
"""
from datetime import date

from common import NOTICE, open_all, print_table
from crowd import quarters

KNOWN = [  # ticker, day, off-exchange shares: read by eye from FINRA's file
    ("AAPL", "2026-09-30", 15_902_818.258075),
    ("BRKB", "2026-09-30", 1_815_854.883029),
]


def main() -> None:
    db = open_all()
    quarter, before = quarters(db, None, date.max)
    problems = []
    inputs = [quarter, before or date.min, date.max, False, 0.2, 3]

    print(f"1. WHAT WAS LOADED for {quarter}\n")
    days, first, last, tickers, no_finra = db.execute("""SELECT count(DISTINCT day), min(day), max(day), count(DISTINCT key),
        count(DISTINCT day) - count(DISTINCT day) FILTER (off_exchange_shares > 0) FROM market.volume WHERE quarter = ?""", [quarter]).fetchone()
    print(f"{days} trading days ({first} to {last}), {tickers:,} tickers with volume")
    if days != 20 or no_finra or (quarter - last).days > 5:
        problems.append("The volume doesn't cover the last 20 trading days (part 1).")

    print("\n\n2. KNOWN ANSWERS, READ BY EYE IN FINRA'S FILE\n")
    for ticker, day, expected in KNOWN:
        got = db.execute("SELECT off_exchange_shares FROM market.volume WHERE key = ? AND day = ?::DATE", [ticker, day]).fetchone()
        if not got:
            print(f"SKIP  {ticker} on {day}: not loaded")
        elif got[0] is not None and abs(got[0] - expected) < 1:
            print(f"OK    {ticker} on {day}: {expected:,.0f} shares off exchanges")
        else:
            print(f"WRONG {ticker} on {day}: expected {expected:,.0f}, got {got[0]}")
            problems.append(f"Known answer is wrong: {ticker}")

    print("\n\n3. DID EVERY STOCK GET A TICKER AND VOLUME? (stocks held by 3 or more funds)\n")
    total, with_ticker, ranked = db.execute("""SELECT count(*), count(ticker), count(place) FROM crowding(?, ?, ?, ?, ?, ?)""", inputs).fetchone()
    print(f"{total:,} stocks: {with_ticker:,} have a ticker, {ranked:,} also have volume and are ranked")
    missing = db.execute("""SELECT issuer, cusip, ticker, funds, round(value_usd / 1e6)::BIGINT FROM crowding(?, ?, ?, ?, ?, ?)
        WHERE place IS NULL ORDER BY value_usd DESC LIMIT 10""", inputs).fetchall()
    if missing:
        print("\nThe biggest ones left out:\n")
        print_table(["Company", "CUSIP", "Ticker", "Funds", "Held $m"], missing)
    if ranked < 0.9 * total:
        problems.append(f"Only {ranked / max(total, 1):.0%} of stocks could be ranked (part 3).")

    print("\n\n4. DOES EACH TICKER BELONG TO THE RIGHT COMPANY?")
    print("   We compare the price in the funds' filings (value / shares) with a price the SEC lists for that ticker.\n")
    prices = db.execute("""
        WITH filed AS (SELECT cusip, median(value_usd / amount) AS price FROM share_holdings
                       WHERE period = ? AND amount > 0 GROUP BY cusip)
        SELECT c.ticker, c.issuer, c.funds, f.price, s.price, s.price_day, abs(f.price / s.price - 1) > 0.15
        FROM crowding(?, ?, ?, ?, ?, ?) c JOIN filed f USING (cusip) JOIN securities(?, ?) s USING (cusip)
        WHERE s.price > 0 AND s.price_day >= ?::DATE - INTERVAL 7 DAY ORDER BY c.funds DESC, c.value_usd DESC""",
        [quarter, *inputs, quarter, date.max, quarter]).fetchall()
    far = [row for row in prices if row[-1]]
    print(f"{len(prices) - len(far):,} of {len(prices):,} prices agree within 15%.")
    if far:
        print("\nThe most widely held ones that don't:\n")
        print_table(["Ticker", "Company", "Funds", "Price in filings", "SEC price", "SEC price day"],
                    [(t, i, n, f"{a:,.2f}", f"{b:,.2f}", d) for t, i, n, a, b, d, _ in far[:10]])
    if len(far) > 0.03 * max(len(prices), 1):
        problems.append(f"{len(far)} prices don't agree (part 4). A few fast movers are normal, but this is a lot.")

    print("\n\n5. WHAT WAS KEPT OUT OF THE RANKING\n")
    kinds = db.execute("""SELECT type, count(*), string_agg(issuer, ', ' ORDER BY issuer) FROM (
        SELECT *, row_number() OVER (PARTITION BY type ORDER BY cusip) AS n FROM securities(?, ?) WHERE type <> 'STOCK')
        GROUP BY type ORDER BY type""", [quarter, date.max]).fetchall()
    print_table(["Type", "Securities", "Examples"], [(t, n, names[:70]) for t, n, names in kinds])

    print("\n\n6. THE TOP STOCK, WORKED OUT AGAIN BY HAND\n")
    top = db.execute("SELECT cusip, ticker, funds, shares, days_to_sell FROM crowding(?, ?, ?, ?, ?, ?) WHERE place = 1 LIMIT 1", inputs).fetchone()
    if top:
        # Straight from the filed rows in Python, without the crowding rules.
        rows = db.execute("""SELECT s.cik, p.amount FROM filing_status s JOIN positions p USING (accession)
            WHERE s.status = 'used' AND s.period = ? AND p.kind = 'SHARES' AND p.cusip = ?""", [quarter, top[0]]).fetchall()
        volumes = db.execute("""SELECT exchange_shares + coalesce(off_exchange_shares, 0) FROM market.volume v
            JOIN market.tickers t ON t.key = v.key AND t.quarter = v.quarter WHERE v.quarter = ? AND t.cusip = ?""", [quarter, top[0]]).fetchall()
        funds, shares = len({cik for cik, n in rows if n}), sum(n for _, n in rows)
        average = sum(v for v, in volumes) / len(volumes)
        days = shares / (average * 0.2)
        same = funds == top[2] and shares == top[3] and abs(days - top[4]) < 0.001
        print(f"{'OK   ' if same else 'WRONG'} {top[1]}: {funds} funds, {shares:,} shares / ({average:,.0f} a day x 20%) = {days:,.1f} days")
        if not same:
            problems.append("The top stock doesn't add up (part 6).")

    print("\n\nRESULT\n")
    print("\n".join(f"LOOK AT: {p}" for p in problems) or "Everything checks out. Next: python crowd.py")
    print(NOTICE)


if __name__ == "__main__":
    main()
