# 🎯 Crowded Trade Detector

Which stocks do the same hedge funds own, and how long would it take them all to get out?

This project reads the SEC's free 13F filings, ranks stocks by how **crowded** they are, and shows the filing behind each number. It runs on your own computer, with no accounts or API keys.

> **For learning, not trading signals.** 13F filings leave out short positions and are public up to 45 days after the quarter ends.

## 🧭 Progress

| Stage | What it does | Status |
|---|---|---|
| 1 | Load filings from 30 hedge funds, with amendments and options handled correctly | ✅ Built |
| 2 | Rank stocks by crowding | ✅ Built |
| 3 | Exit game: when does holding stop being the best choice? | Planned |
| 4 | Explain why funds own a stock, using AI that cites its sources | Planned |
| 5 | Test on the past: did crowded stocks fall more? | Planned |

## 🧩 How it works

```mermaid
flowchart LR
    A["SEC 13F filings<br/>who owns what"] --> D[("DuckDB")]
    B["SEC ticker files<br/>CUSIP to ticker"] --> D
    C["SEC and FINRA volume<br/>how much trades each day"] --> D
    D --> E["Checks"]
    D --> F["Crowding ranking"]
    style D fill:#1746c7,color:#fff,stroke:#1746c7
    style F fill:#c2185b,color:#fff,stroke:#c2185b
```

Three rules hold at every stage:

1. **Numbers come from code and DuckDB, never from AI.** No AI is used so far.
2. **Every result shows its filing date**, because that is when the public could first see it.
3. **Every report says that short positions are missing.**

## 🚀 Run it

You need Python 3.11 or newer. The downloads are about 250 MB.

```bash
git clone https://github.com/jonathannicolasdev/crowded-trades.git
cd crowded-trades
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest
```

The SEC asks programs to say who is calling, so put in your own email. It is sent with each download and not saved in any file.

```bash
export SEC_EMAIL="you@example.com"
```

**Stage 1:** download the filings, build the database and check it.

```bash
python download.py
python build.py
python check.py
```

**Stage 2:** get tickers and trading volume, check them, then see the ranking.

```bash
python market.py
python check_crowding.py
python crowd.py
```

## 🔍 Things to try

| To | Run |
|---|---|
| See one fund | `python fund.py farallon` |
| See only what was public on a date | `python fund.py farallon --quarter 2026-06-30 --as-of 2026-09-01` |
| See who owns a stock | `python crowd.py --stock KVUE` |
| Rank without the multi-manager and quant funds | `python crowd.py --sort focused` |
| Assume slower selling | `python crowd.py --pace 10` |

**To change the funds,** set `include` to `yes` or `no` in `funds.csv`, then run `build.py` and `check.py` again. To add one, find its CIK with the [SEC company search](https://www.sec.gov/edgar/searchedgar/companysearch). The `style` column is this project's own label, not the SEC's.

## 📏 How crowding is measured

Only company stocks held by 3 or more funds are ranked. ETFs, warrants, preferred stock and options are kept out.

| Measure | How it is worked out |
|---|---|
| Funds | How many of the funds own the stock |
| Average weight | The position as a share of the fund's reported shares, averaged over its owners |
| Days to sell | All their shares ÷ 20% of an average day's volume |
| Change | Funds owning it now, minus one quarter earlier. Only funds with both reports count |

Each measure becomes a score from 0 to 1 by comparing the stock with the others. The crowding score is their average. **The equal weights and the 20% are assumptions, not facts.**

## 📝 How filings are handled

| Situation | What the code does |
|---|---|
| Restatement | Replaces everything filed before it for that quarter |
| "New holdings" amendment | Adds its rows to the full report, from its own filing date |
| Amendment whose original isn't loaded | Leaves it out, because it is only part of the portfolio |
| Amendment with no type | Leaves it out and warns you |
| Puts, calls and convertible debt | Kept apart from shares |
| Values filed before January 3, 2023 | Multiplied by 1,000, because they were filed in thousands |

**Why this matters:** in November 2026, Farallon amended its June report to reveal three positions it had kept confidential, worth $1.4 billion. The `--as-of` option keeps them hidden until the day they became public.

## 📊 Where the data comes from

| Data | Source |
|---|---|
| Holdings | [SEC Form 13F data sets](https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets) |
| Volume on exchanges | [SEC market structure data](https://www.sec.gov/data-research/sec-markets-data/marketstructuredata-security) |
| Volume off exchanges | [FINRA daily files](https://www.finra.org/finra-data/browse-catalog/short-sale-volume) |
| CUSIP to ticker | [SEC fails-to-deliver files](https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data), used only as a dictionary |

Volume is averaged over the last 20 trading days of the quarter. It leaves out the opening and closing auctions, so days to sell are somewhat overstated. For Apple on October 1, 2019, the two sources add up to 88% of the volume usually quoted.

## ⚠️ Good to know

- Short positions are missing, and so are options a fund has sold. A fund that looks bullish may be hedged.
- Holdings are a snapshot of the quarter's last day. Funds may have sold since.
- An option's value is that of the shares it covers, not what the fund paid.
- Funds can keep some positions confidential and reveal them months later.
- Two share classes of one company, like GOOG and GOOGL, are ranked separately.
- The SEC publishes filings as sent, mistakes included.

## 📁 Files

| File | What it does |
|---|---|
| `funds.csv` | The list of funds |
| `download.py` | Gets the 13F filings |
| `build.py` | Builds the database |
| `rules.sql` | Rules for amendments and options |
| `check.py` | Checks the filings |
| `fund.py` | Shows one fund |
| `market.py` | Gets tickers and trading volume |
| `crowding.sql` | Rules for crowding |
| `check_crowding.py` | Checks tickers and volume |
| `crowd.py` | Shows the ranking, or one stock |
| `common.py` | Code the scripts share |
| `tests/` | Tests with small made-up filings |

## Built with

[DuckDB](https://duckdb.org/) · [Python](https://www.python.org/) · [HTTPX](https://www.python-httpx.org/) · [pytest](https://pytest.org/)
