"""Save 2 years of daily prices for stage 5 and the exit game, before the oldest days drop out of Massive's free plan.

    python save_prices.py

About 500 days at 5 requests a minute takes roughly 1 hour and 45 minutes. You can stop it at any time
with Ctrl + C and run it again later: finished days are kept. It starts with the oldest day.
"""
from datetime import date, timedelta

import httpx

import prices
from download import friendly_errors
from market import FILES, MASSIVE, Massive, ask_for_key, keep


def days_to_get(today: date) -> list[date]:
    """Weekdays from almost 2 years ago up to 3 days ago. The newest days may not be complete yet."""
    first = today - timedelta(days=727)
    return [d for d in (first + timedelta(n) for n in range((today - first).days - 2)) if d.weekday() < 5]


def main() -> None:
    days = days_to_get(date.today())
    todo = [d for d in days if not (FILES / f"volume-{d}.json").exists()]
    splits = f"splits-{days[0]}-{days[-1]}"
    print(f"{len(days) - len(todo)} of {len(days)} weekdays are already saved.")
    try:
        if todo or not (FILES / f"{splits}.json").exists():
            if todo:
                print(f"The other {len(todo)} take about {len(todo) * 12.2 / 60:.0f} minutes. Keep your Mac awake. Ctrl + C stops, and nothing is lost.")
            massive = Massive(ask_for_key(), httpx.Client(timeout=60))
            with friendly_errors():
                # Splits come first. Without them, a 10-for-1 split would look like a 90% crash.
                keep(splits, lambda: [[r["ticker"], r["execution_date"], r["split_from"], r["split_to"]] for r in massive.all_pages(
                    "/stocks/v1/splits", {"execution_date.gte": str(days[0]), "execution_date.lte": str(days[-1]), "limit": 5000})])
                for n, day in enumerate(todo, 1):
                    keep(f"volume-{day}", lambda: [[r["T"], r["v"], r["c"]] for r in massive.get(
                        f"{MASSIVE}/v2/aggs/grouped/locale/us/market/stocks/{day}", {"adjusted": "false"}).get("results") or []])
                    print(f"\r{day}: {n} of {len(todo)}", end="", flush=True)
        print("\nAll saved.")
    except KeyboardInterrupt:
        print("\nStopped. Run it again to continue.")
    if (FILES / f"{splits}.json").exists():
        print("Putting the days into one database...")
        print(f"Done: {prices.build()} trading days. If the app is open, start it again to use them.")


if __name__ == "__main__":
    main()
