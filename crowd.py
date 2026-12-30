"""Stage 2: which stocks are the most crowded?

    python crowd.py                      the ranking
    python crowd.py --stock KVUE         who owns one stock
    python crowd.py --pace 10            assume funds sell more slowly
    python crowd.py --as-of 2026-11-14   use only filings public by that day
"""
import argparse
import sys
from datetime import date

from common import NOTICE, open_all, print_table

VOLUME_NOTE = """- Daily volume is SEC exchange volume plus FINRA off-exchange volume, averaged over the last
  20 trading days of the quarter. THIS IS TOO LOW, by a different amount for each stock: only
  about half of the real volume for Mastercard. It is also missing for foreign companies and
  REITs. So days to sell is too high, and the order of this ranking is not reliable yet.
- "Days to sell" assumes these funds sell together, at {pace:g}% of a normal day's trading.
  In a panic, volume and prices would both be different."""


def percent(value, digits=1, sign=False) -> str:
    return "" if value is None else f"{value * 100:{'+' if sign else ''},.{digits}f}%"


def quarters(db, wanted: date | None, as_of: date) -> tuple[date, date | None]:
    """The quarter to rank, and the one before it if that is loaded."""
    ready = [r[0] for r in db.execute("""SELECT DISTINCT quarter FROM market.volume
        WHERE quarter IN (SELECT period FROM holdings_as_of(?)) ORDER BY 1 DESC""", [as_of]).fetchall()]
    if not ready or (wanted and wanted not in ready):
        sys.exit("Ready to rank: " + (", ".join(map(str, ready)) or "nothing") +
                 ". For another quarter, run: python market.py --quarter YYYY-MM-DD")
    quarter = wanted or ready[0]
    before = db.execute("""SELECT max(period) FROM holdings_as_of(?)
        WHERE period < ?::DATE AND period >= ?::DATE - INTERVAL 100 DAY""", [as_of, quarter, quarter]).fetchone()[0]
    return quarter, before


def show_ranking(db, quarter, before, args) -> None:
    inputs = [quarter, before or date.min, args.as_of]
    rows = db.execute("""
        SELECT a.place, f.place, a.ticker, a.issuer, a.funds, a.funds_change, f.funds, a.avg_weight,
               round(a.value_usd / 1e6)::BIGINT, a.days_to_sell, a.shares_change, a.maybe_split, a.score, a.last_filed
        FROM crowding(?, ?, ?, false, ?, ?) a
        LEFT JOIN crowding(?, ?, ?, true, ?, ?) f USING (cusip)
        WHERE a.place IS NOT NULL ORDER BY a.place, a.cusip""",
        [*inputs, args.pace / 100, args.min_funds] * 2).fetchall()
    if not rows:
        sys.exit(f"No stock is held by {args.min_funds} or more of your funds.")
    count = db.execute("SELECT count(DISTINCT cik) FROM holdings_as_of(?) WHERE period = ?", [args.as_of, quarter]).fetchone()[0]
    print(f"CROWDED STOCKS on {quarter}: {len(rows):,} stocks held by {args.min_funds} or more of {count} funds\n")
    if args.sort == "focused":
        rows = sorted((r for r in rows if r[1]), key=lambda r: r[1])
    print_table(["Rank", "Focused", "Ticker", "Company", "Funds", "Change", "Weight", "Held $m", "Days", "Shares", "Score", "Filed"],
                [(r[0], r[1], r[2], r[3][:22], r[4], "" if r[5] is None else f"{r[5]:+d}", percent(r[7]), r[8],
                  f"{r[9]:,.1f}", "split?" if r[11] else percent(r[10], 0, True), f"{r[12]:.2f}", r[13])
                 for r in rows[:args.top]])
    left_out = db.execute("""SELECT coalesce(ticker, issuer) FROM crowding(?, ?, ?, false, ?, ?)
        WHERE place IS NULL ORDER BY funds DESC, value_usd DESC""", [*inputs, args.pace / 100, args.min_funds]).fetchall()
    print("""
HOW TO READ IT
- Funds: how many of your funds own it. Change: compared with one quarter earlier.
- Focused: the same ranking without the multi-manager and quant funds, which own a bit of everything.
- Weight: how big the position is for the average fund that owns it.
- Days: days to sell. TOO HIGH for now, see the end. Shares: change in shares held.
- Score: the average of four scores from 0 to 1, for funds, change, weight and days to sell.
- split?: the company probably split its shares, so the change in shares means nothing.""")
    if not before:
        print("- There is no earlier quarter loaded, so nothing can be said about change.")
    if left_out:
        names = ", ".join(row[0] for row in left_out[:8])
        print(f"- Left out for lack of volume data: {len(left_out)} ({names}{', ...' if len(left_out) > 8 else ''})")


def show_stock(db, quarter, before, args) -> None:
    found = db.execute("""SELECT cusip, ticker, issuer, type, adv, exchange_adv, off_exchange_adv
        FROM securities(?, ?) WHERE regexp_replace(ticker, '[^A-Z0-9]', '', 'g') = regexp_replace(upper(?), '[^A-Z0-9]', '', 'g')
        OR cusip = upper(?)""", [quarter, args.as_of, args.stock, args.stock]).fetchall()
    if not found:
        sys.exit(f"None of your funds reported shares of {args.stock} on {quarter}. Use a ticker, like KVUE, or a CUSIP.")
    for cusip, ticker, issuer, kind, adv, exchange, off in found:
        print(f"{ticker or cusip}: {issuer} ({kind.lower()}, CUSIP {cusip}) on {quarter}\n")
        rows = db.execute("""SELECT fund, style, shares, value_usd, weight, shares / (? * ?), shares_before,
                CASE WHEN shares IS NULL THEN 'sold' WHEN NOT comparable THEN 'no earlier report'
                     WHEN shares_before IS NULL THEN 'new' ELSE NULL END,
                shares / shares_before - 1, coalesce(last_filed, before_filed)
            FROM positions_in(?, ?, ?, false) WHERE cusip = ? ORDER BY shares DESC NULLS LAST, fund""",
            [adv, args.pace / 100, quarter, before or date.min, args.as_of, cusip]).fetchall()
        print_table(["Fund", "Style", "Shares", "Value $", "Weight", "Days alone", "Shares before", "Change", "Filed"],
                    [(f, s, n, v, percent(w), "" if d is None else f"{d:,.1f}", b, note or percent(c, 0, True), filed)
                     for f, s, n, v, w, d, b, note, c, filed in rows])
        total = sum(r[2] or 0 for r in rows)
        if adv:
            print(f"\nAverage day: {exchange:,.0f} shares on exchanges + {off:,.0f} off exchanges = {adv:,.0f}")
            print(f"Days to sell: {total:,} shares / ({adv:,.0f} x {args.pace:g}%) = {total / (adv * args.pace / 100):,.1f}")
        else:
            print("\nThere is no volume data for this one, so days to sell can't be worked out.")
        options = db.execute("""SELECT fund, kind, amount, value_usd, last_filed FROM holdings_as_of(?)
            WHERE period = ? AND cusip = ? AND kind IN ('PUT', 'CALL') ORDER BY value_usd DESC""",
            [args.as_of, quarter, cusip]).fetchall()
        if options:
            print("\nOptions, not counted above:\n")
            print_table(["Fund", "Kind", "Shares covered", "Value $", "Filed"], options)
        print()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stock", help="show who owns one stock, by ticker or CUSIP")
    parser.add_argument("--quarter", type=date.fromisoformat, help="quarter end, like 2026-09-30")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.max, help="use only filings public by this day")
    parser.add_argument("--pace", type=float, default=20, help="percent of daily volume the funds can sell (default 20)")
    parser.add_argument("--min-funds", type=int, default=3, help="ignore stocks held by fewer funds (default 3)")
    parser.add_argument("--sort", choices=["all", "focused"], default="all")
    parser.add_argument("--top", type=int, default=25)
    args = parser.parse_args()
    if not 0 < args.pace <= 100 or args.min_funds < 1:
        sys.exit("--pace must be between 0 and 100, and --min-funds at least 1.")
    db = open_all()
    quarter, before = quarters(db, args.quarter, args.as_of)
    (show_stock if args.stock else show_ranking)(db, quarter, before, args)
    print(NOTICE)
    print(VOLUME_NOTE.format(pace=args.pace))


if __name__ == "__main__":
    main()
