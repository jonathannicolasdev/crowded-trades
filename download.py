"""Step 1: download the SEC's free 13F data sets into data/raw.

    python download.py              the 2 newest data sets
    python download.py --sets 4     the 4 newest
"""
import argparse
import os
import re
import sys
import zipfile
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin

import httpx

from common import RAW

PAGE = "https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets"


def last_day(name: str) -> date | None:
    """When a data set ends, from its file name. The SEC has used two styles of name."""
    if m := re.search(r"-(\d{2}[a-z]{3}\d{4})_form13f\.zip$", name.lower()):
        return datetime.strptime(m[1], "%d%b%Y").date()
    if m := re.search(r"(\d{4})q([1-4])_form13f\.zip$", name.lower()):
        return date(int(m[1]), int(m[2]) * 3, 28)  # close enough for sorting
    return None


def find_sets(html: str) -> list[str]:
    """Every data set link on the SEC page, newest first."""
    links = {urljoin(PAGE, link) for link in re.findall(r'href="([^"]+_form13f\.zip)"', html, re.I)}
    return sorted((link for link in links if last_day(link)), key=last_day, reverse=True)


def web_client() -> httpx.Client:
    email = os.getenv("SEC_EMAIL", "")
    if "@" not in email or email == "you@example.com":
        sys.exit('The SEC asks programs to say who is calling. Use your own email:\n  export SEC_EMAIL="..."')
    return httpx.Client(headers={"User-Agent": f"crowded-trades learning project {email}"},
                        timeout=60, follow_redirects=True)


def fetch(web: httpx.Client, link: str, path: Path) -> None:
    """Download one file, unless it is already here."""
    if path.exists():
        print(f"Already here: {path.name}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")  # an interrupted download is never mistaken for a good one
    with web.stream("GET", link) as response, open(part, "wb") as file:
        response.raise_for_status()
        total, done = int(response.headers.get("content-length", 0)), 0
        for chunk in response.iter_bytes(1 << 20):
            done += file.write(chunk)
            size = f" of {total / 1e6:.0f}" if total else ""
            print(f"\rDownloading {path.name}: {done / 1e6:.0f}{size} MB", end="", flush=True)
    print()
    if path.suffix == ".zip" and not zipfile.is_zipfile(part):
        part.unlink()
        sys.exit(f"{path.name} did not arrive as a valid zip. Run this again.")
    part.rename(path)


@contextmanager
def friendly_errors():
    try:
        yield
    except httpx.HTTPStatusError as error:
        sys.exit(f"\n{error.request.url} answered {error.response.status_code}.\n"
                 "Check SEC_EMAIL, wait 10 minutes, then run this again.")
    except httpx.HTTPError as error:
        sys.exit(f"\nThe download failed ({type(error).__name__}). Check your internet, then run this again.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sets", type=int, default=2, help="how many of the newest data sets to get")
    count = parser.parse_args().sets
    with web_client() as web, friendly_errors():
        page = web.get(PAGE)
        page.raise_for_status()
        sets = find_sets(page.text)[:count]
        if not sets:
            sys.exit(f"No data sets found on the SEC page. Download the zips by hand into {RAW}\n  {PAGE}")
        for link in sets:
            fetch(web, link, RAW / link.rsplit("/", 1)[1])
    print("Done. Next: python build.py")


if __name__ == "__main__":
    main()
