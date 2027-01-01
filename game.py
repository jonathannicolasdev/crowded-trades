"""Stage 3: the exit game. Each fund holds or sells. When does holding stop being the best choice?

    python game.py                          the 25 most crowded stocks, easiest to tip first
    python game.py SE                       one stock, step by step
    python game.py SE --start "Tiger Global" --start Coatue
    python game.py SE --gain 5 --cost 1 --strength 2 --spread 0

THE RULES
  Sell now:  you lose the cost of selling.
  Hold:      you get the gain you expect, minus the price drop caused by the funds that sell.
  A fund sells only when that is strictly better than holding.

The price drop uses the "square-root law" from market research:
  drop = strength x normal daily move x square root of (shares sold / shares traded on a normal day)
"""
import argparse
import sys
import textwrap
from dataclasses import dataclass
from datetime import date
from math import sqrt

from common import NOTICE, open_all, print_table

MOST_DROP = 0.95  # a price can't fall by more than all of it


@dataclass(frozen=True)
class Assumptions:
    """These are guesses to play with. Nothing in a filing tells us what they are."""
    gain: float = 0.03      # what the average fund expects to gain by holding
    cost: float = 0.005     # what it costs to sell now
    strength: float = 1.0   # how hard selling pushes the price. Research finds about 1
    spread: float = 0.5     # how much the funds disagree about the gain. 0 = all the same


@dataclass(frozen=True)
class Owner:
    fund: str
    shares: float
    weight: float  # how much of the fund is in this stock


def price_drop(sold: float, adv: float, move: float, rules: Assumptions) -> float:
    return min(rules.strength * move * sqrt(sold / adv), MOST_DROP)


def expected_gains(owners: list[Owner], rules: Assumptions) -> dict[str, float]:
    """Funds with more of their money in the stock are assumed to expect more from it. The average stays the same."""
    order = sorted(owners, key=lambda o: (o.weight, o.fund))
    last = len(order) - 1
    return {o.fund: rules.gain * (1 + rules.spread * (2 * i / last - 1 if last else 0)) for i, o in enumerate(order)}


def tipping_shares(gain: float, adv: float, move: float, rules: Assumptions) -> float | None:
    """How many shares others can sell before selling becomes better than holding."""
    limit = gain + rules.cost
    if limit >= MOST_DROP or rules.strength * move <= 0:
        return None
    return adv * (limit / (rules.strength * move)) ** 2


def should_sell(gain: float, drop: float, rules: Assumptions) -> bool:
    """Only when selling is truly better. The tiny number absorbs rounding, so an exact tie means hold."""
    return gain - drop < -rules.cost - 1e-12


def play(owners: list[Owner], start: set[str], adv: float, move: float, rules: Assumptions) -> list[list[str]]:
    """Some funds start selling. Each round, every fund that is now better off selling joins them."""
    gains = expected_gains(owners, rules)
    selling = {o.fund for o in owners if o.fund in start}
    rounds = [sorted(selling)]
    while True:
        drop = price_drop(sum(o.shares for o in owners if o.fund in selling), adv, move, rules)
        joining = sorted(o.fund for o in owners if o.fund not in selling and should_sell(gains[o.fund], drop, rules))
        if not joining:
            return rounds
        selling |= set(joining)
        rounds.append(joining)


def worst_ending(owners: list[Owner], adv: float, move: float, rules: Assumptions) -> set[str]:
    """Start from everyone selling, and let funds go back to holding if that is no worse for them.

    Whoever is left would all be right to sell, as long as each expects the others to.
    """
    gains = expected_gains(owners, rules)
    selling = {o.fund: o.shares for o in owners}
    while True:
        total = sum(selling.values())
        back = [f for f, shares in selling.items() if not should_sell(gains[f], price_drop(total - shares, adv, move, rules), rules)]
        if not back:
            return set(selling)
        for fund in back:
            del selling[fund]


def starters_needed(owners: list[Owner], adv: float, move: float, rules: Assumptions) -> int | None:
    """If the biggest owners sell first, how many must start before at least half of the others follow?

    If more than half of the owners would have to start it, we don't call it a run.
    """
    order = [o.fund for o in sorted(owners, key=lambda o: (-o.shares, o.fund))]
    for count in range(1, len(order) // 2 + 1):
        followers = sum(map(len, play(owners, set(order[:count]), adv, move, rules)[1:]))
        if 2 * followers >= len(order) - count:
            return count
    return None


def summary(owners: list[Owner], adv: float, move: float, rules: Assumptions) -> dict:
    total = sum(o.shares for o in owners)
    tip = tipping_shares(rules.gain, adv, move, rules)
    return {
        "full_drop": price_drop(total, adv, move, rules),
        "tip": tip / total if tip is not None and tip < total else None,  # as a share of what these funds hold
        "starters": starters_needed(owners, adv, move, rules),
    }


def full_game(owners: list[Owner], start: set[str], adv: float, move: float, rules: Assumptions) -> dict:
    total = sum(o.shares for o in owners)
    size = {o.fund: o.shares for o in owners}
    gains = expected_gains(owners, rules)
    sold, rounds = 0.0, []
    for funds in play(owners, start, adv, move, rules):
        sold += sum(size[f] for f in funds)
        rounds.append({"funds": funds, "sold": sold / total, "drop": price_drop(sold, adv, move, rules)})
    selling = {f for step in rounds for f in step["funds"]}
    worst = worst_ending(owners, adv, move, rules)
    return {
        **summary(owners, adv, move, rules),
        "move": move, "adv": adv, "total": total, "gain": rules.gain,
        # Expecting less than this, an average fund would be better off leaving before the others.
        "needed_gain": max(0.0, price_drop(total, adv, move, rules) - rules.cost),
        "owners": [{"fund": o.fund, "share": o.shares / total, "gain": gains[o.fund]} for o in sorted(owners, key=lambda o: (-o.shares, o.fund))],
        "rounds": rounds,
        "holding": [o.fund for o in owners if o.fund not in selling],
        "worst": len(worst), "worst_drop": price_drop(sum(size[f] for f in worst), adv, move, rules),
        "curve": [{"sold": i / 50, "hold": rules.gain - price_drop(total * i / 50, adv, move, rules), "sell": -rules.cost} for i in range(51)],
    }


def loss_limits(owners: list[Owner], limit: float) -> dict[str, float]:
    """How far the price can fall before each fund must sell. The average is the limit you choose.

    Limits run from half to one and a half times that. Funds with more of their money in the stock reach theirs first,
    because the same fall costs them more. Nothing in a filing tells us the real limits.
    """
    order = sorted(owners, key=lambda o: (-o.weight, o.fund))
    last = len(order) - 1
    return {o.fund: limit * (0.5 + i / last if last else 1) for i, o in enumerate(order)}


def shock(owners: list[Owner], adv: float, move: float, rules: Assumptions, news: float, limit: float) -> dict:
    """Bad news hits. Funds past their loss limit must sell, which pushes the price lower and can force the next ones."""
    limits = loss_limits(owners, limit)
    forced: list[dict] = []
    selling: set[str] = set()
    total = news
    while joining := sorted((o.fund for o in owners if o.fund not in selling and limits[o.fund] <= total + 1e-12), key=lambda f: (limits[f], f)):
        selling |= set(joining)
        drop = price_drop(sum(o.shares for o in owners if o.fund in selling), adv, move, rules)
        total = 1 - (1 - news) * (1 - drop)  # the second fall starts from the lower price
        forced.append({"funds": joining, "total": total})
    return {"news": news, "limit": limit, "total": total, "crowd": total - news, "rounds": forced, "forced": len(selling),
            "owners": len(owners), "holding": [f for f in limits if f not in selling], "move": move}


def percent(value: float | None, digits: int = 0) -> str:
    return "never" if value is None else f"{value * 100:.{digits}f}%"


GAME_NOTICE = """- This is a thought experiment with assumed numbers. It shows what could be fragile, not what will happen.
- The price formula comes from orders far smaller than all these funds selling together, so big drops are rough.
- Real funds can't see each other sell, can sell part of a position, and are not the only owners."""


def main() -> None:
    from crowd import quarters

    parser = argparse.ArgumentParser(formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__)
    parser.add_argument("stock", nargs="?", help="a ticker, like SE")
    parser.add_argument("--start", action="append", default=[], help="a fund that sells first. Repeat it for more funds")
    parser.add_argument("--gain", type=float, default=3, help="expected gain from holding, in percent")
    parser.add_argument("--cost", type=float, default=0.5, help="cost of selling now, in percent")
    parser.add_argument("--strength", type=float, default=1, help="how hard selling pushes the price")
    parser.add_argument("--spread", type=float, default=50, help="how much funds disagree, 0 to 100")
    args = parser.parse_args()
    if min(args.gain, args.cost) < 0 or args.strength <= 0 or not 0 <= args.spread <= 100:
        sys.exit("--gain and --cost can't be negative, --strength must be above 0, and --spread is 0 to 100.")
    rules = Assumptions(args.gain / 100, args.cost / 100, args.strength, args.spread / 100)

    db = open_all()
    quarter, before = quarters(db, None, date.max)
    inputs = [quarter, before or date.min, date.max]
    stocks = db.execute("""SELECT cusip, ticker, issuer, adv, daily_move, days_to_sell, last_filed, place
        FROM crowding(?, ?, ?, false, 0.2, 3) WHERE place IS NOT NULL AND daily_move > 0 ORDER BY place, cusip""", inputs).fetchall()
    owners: dict[str, list[Owner]] = {}
    for cusip, *owner in db.execute("SELECT cusip, fund, shares, weight FROM positions_in(?, ?, ?, false) WHERE shares > 0", inputs).fetchall():
        owners.setdefault(cusip, []).append(Owner(*owner))
    print(f"ASSUMED: holding gains {args.gain:g}%, selling costs {args.cost:g}%, strength {args.strength:g}, disagreement {args.spread:g}%\n")

    if not args.stock:
        rows = [(s, summary(owners[s[0]], s[3], s[4], rules)) for s in stocks[:25]]
        rows.sort(key=lambda r: (r[1]["tip"] is None, r[1]["tip"], r[0][7]))
        print_table(["Ticker", "Company", "Owners", "Normal day", "If all sell", "Tips at", "Starters", "Filed"],
                    [(s[1], s[2][:24], len(owners[s[0]]), percent(s[4], 1), percent(r["full_drop"], 1), percent(r["tip"]),
                      r["starters"] or "no run", s[6]) for s, r in rows])
        print("""
- Normal day: how much the price usually moves in a day. If all sell: the estimated price drop.
- Tips at: the share of these funds' stock that must be sold before holding stops being best for the average fund.
- Starters: how many of the biggest owners must sell first before at least half of the others follow.""")
    else:
        found = [s for s in stocks if s[1].upper() == args.stock.upper()]
        if not found:
            sys.exit(f"{args.stock} isn't in the ranking. Use a ticker from: python crowd.py")
        cusip, ticker, name, adv, move, _, filed, _ = found[0]
        mine = owners[cusip]
        names = {o.fund.lower(): o.fund for o in mine}
        if unknown := [f for f in args.start if f.lower() not in names]:
            sys.exit(f"Not an owner of {ticker}: {', '.join(unknown)}\nOwners: {', '.join(sorted(names.values()))}")
        start = {names[f.lower()] for f in args.start} or {max(mine, key=lambda o: (o.shares, o.fund)).fund}
        game = full_game(mine, start, adv, move, rules)
        print(f"{ticker}: {name}, {len(mine)} owners, latest filing {filed}\n")
        def names_of(funds: list[str]) -> str:
            return textwrap.fill(", ".join(funds) or "nobody", 90, initial_indent="    ", subsequent_indent="    ")

        for i, step in enumerate(game["rounds"]):
            print(f"{'START' if i == 0 else f'ROUND {i}'}: {len(step['funds'])} sell. {percent(step['sold'])} of the group's stock is sold, price down {percent(step['drop'], 1)}")
            print(names_of(step["funds"]))
        print(f"STILL HOLDING: {len(game['holding'])}")
        print(names_of(game["holding"]) + "\n")
        print(f"The average fund stops holding once {percent(game['tip'])} of the group's shares are sold." if game["tip"] is not None
              else f"Even if all of them sold, the price drop of {percent(game['full_drop'], 1)} wouldn't be enough reason for the average fund to leave.")
        print(f"If everyone expected a run, {game['worst']} of {len(mine)} would be right to sell." if game["worst"] else "A run can't hold together: funds would do better by holding.")
    print(NOTICE)
    print(GAME_NOTICE)


if __name__ == "__main__":
    main()
