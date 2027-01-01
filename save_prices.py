"""Save 2 years of daily prices for stage 5, before the oldest days drop out of Massive's free plan.

    python save_prices.py

About 500 days at 5 requests a minute takes roughly 1 hour and 45 minutes. You can stop it at any time
with Ctrl + C and run it again later: finished days are kept. It starts with the oldest day.
"""
from datetime import date, timedelta

import httpx

from download import friendly_errors
from market import FILES, MASSIVE, Massive, ask_for_key, keep


def days_to_get(today: date) -> list[date]:
    """Weekdays from almost 2 years ago up to 3 days ago. The newest days may not be complete yet."""
    first = today - timedelta(days=727)
    return [d for d in (first + timedelta(n) for n in range((today - first).days - 2)) if d.weekday() < 5]


def main() -> None:
    days = days_to_get(date.today())
    todo = [d for d in days if not (FILES / f"volume-{d}.json").exists()]
    print(f"{len(days) - len(todo)} of {len(days)} weekdays are already saved.")
    if not todo:
        return
    print(f"The other {len(todo)} take about {len(todo) * 12.2 / 60:.0f} minutes. Keep your Mac awake. Ctrl + C stops, and nothing is lost.")
    massive = Massive(ask_for_key(), httpx.Client(timeout=60))
    try:
        with friendly_errors():
            for n, day in enumerate(todo, 1):
                keep(f"volume-{day}", lambda: [[r["T"], r["v"], r["c"]] for r in massive.get(
                    f"{MASSIVE}/v2/aggs/grouped/locale/us/market/stocks/{day}", {"adjusted": "false"}).get("results") or []])
                print(f"\r{day}: {n} of {len(todo)}", end="", flush=True)
            first = days[0]
            keep(f"splits-{first}-{days[-1]}", lambda: [[r["ticker"], r["execution_date"], r["split_from"], r["split_to"]] for r in massive.all_pages(
                "/stocks/v1/splits", {"execution_date.gte": str(first), "execution_date.lte": str(days[-1]), "limit": 5000})])
        print("\nAll saved.")
    except KeyboardInterrupt:
        print("\nStopped. Run it again to continue.")


if __name__ == "__main__":
    main()
