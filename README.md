# 🎯 Crowded Trade Detector

Which stocks do the same hedge funds own, and how long would it take them all to get out?

Picture a full cinema with one small door. It's fine until everyone wants to leave at once. A stock is **crowded** when many funds own it and it would take them a long time to sell.

This project reads the SEC's free 13F filings, ranks stocks by how crowded they are, and links each position to the filing it came from. It runs on your own computer. You need one free account, for trading volume.

**An example with made-up numbers:** 10 funds own 30 million shares of a company, and 5 million shares trade on a normal day. If together the funds can be 20% of that trading, they sell 1 million a day and need **30 trading days, about 6 weeks**, to get out.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/summary-dark.png">
  <img src="docs/summary-light.png" alt="The Summary page: how many funds own the most crowded stock, how many trading days they would need to sell it, and what changed since last quarter">
</picture>

*Every screenshot here uses made-up companies and funds.*

> **For learning, not trading signals.** 13F filings leave out short positions and are public up to 45 days after the quarter ends.

## 🧭 Progress

| Stage | What it does | Status |
|---|---|---|
| 1 | Load filings from 30 hedge funds, with amendments and options handled correctly | ✅ Built |
| 2 | Rank stocks by crowding, and explore the result in a web app | ✅ Built |
| 3 | Exit game: when does holding stop being the best choice? | ✅ Built |
| 4 | Explain why funds own a stock, using AI that cites its sources | Planned |
| 5 | Test on the past: did crowded stocks fall more? | Planned |

## 🧩 How it works

```mermaid
flowchart LR
    A["SEC 13F filings<br/>who owns what"] --> D[("DuckDB")]
    B["SEC ticker files<br/>CUSIP to ticker"] --> D
    C["Massive volume<br/>how much trades each day"] --> D
    D --> E["Checks"]
    D --> F["Crowding ranking"]
    F --> H["Exit game"]
    F --> G["Web app"]
    H --> G
    style D fill:#1746c7,color:#fff,stroke:#1746c7
    style F fill:#c2185b,color:#fff,stroke:#c2185b
```

Three rules hold at every stage:

1. **Numbers come from code and DuckDB, never from AI.** No AI is used so far.
2. **Every result shows its filing date**, because that is when the public could first see it.
3. **Every report says that short positions are missing.**

## 🚀 Run it

You need Python 3.11 or newer. The first setup downloads about 250 MB and takes around 15 minutes, mostly waiting.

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

**Stage 2:** get tickers and trading volume, check them, then see the ranking. This needs a free [Massive](https://massive.com) account. `market.py` asks for your key, keeps it hidden and doesn't save it. The free plan is slow, so the first run takes about 7 minutes.

```bash
python market.py
python check_crowding.py
python crowd.py
```

## 🖥️ See it in your browser

```bash
python app.py
```

It opens <http://localhost:8010>, which only your own computer can reach. Press `Ctrl + C` to stop it. No internet connection is needed once the data is loaded.

**To open it again another day:**

```bash
cd crowded-trades
source .venv/bin/activate
python app.py
```

**Summary** is the picture at the top of this page: the most crowded stocks in plain words. Pick one to see who owns it, how long selling would take and what changed.

**Who owns what** shows every crowded stock against every fund. Stronger color means a bigger share of that fund: darker in light mode, brighter in dark mode.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/grid-dark.png">
  <img src="docs/grid-light.png" alt="A grid with companies as rows and funds as columns. Filled squares show who owns what">
</picture>

**What changed** shows where funds bought in or sold out since last quarter.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/changes-dark.png">
  <img src="docs/changes-light.png" alt="Two lists of bars: stocks that more funds bought into, and stocks that more funds sold out of">
</picture>

**The funds** shows how much of each fund sits in the most crowded stocks.

**Exit game** lets you ask what happens if some funds start selling. It is explained [below](#-the-exit-game).

You can change how fast the funds sell, or hide the five that own a bit of everything. Click any company or fund for its positions, options, filing dates and a link to each filing on sec.gov.

The page is built with React. The finished build is included, so you don't need Node to run it. To change it, install [Node](https://nodejs.org/), then:

```bash
cd web
npm install
npm run build
```

## 🔄 When new filings come out

Funds file up to 45 days after each quarter ends, and the SEC publishes the combined data a few weeks later. Then run:

```bash
export SEC_EMAIL="you@example.com"
python download.py
python build.py
python check.py
python market.py
python check_crowding.py
```

Files you already have are not downloaded again.

## 🔍 Things to try

These run in the Terminal, from the project folder.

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

Each measure becomes a score by comparing the stock with all the others. The crowding score is the average of the four, shown from 0 to 100 in the app and from 0 to 1 in the Terminal. **The equal weights and the 20% are assumptions, not facts.**

## 🎲 The exit game

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/game-dark.png">
  <img src="docs/game-light.png" alt="The Exit game page: a chart where holding falls below selling, a choice of who sells first, and who follows">
</picture>

Each fund has two choices, a simple version of a bank run:

- **Sell now:** it loses the cost of selling.
- **Hold:** it gets the gain it expects, minus the price drop caused by the funds that sell.

A fund sells only when that is truly better. When one fund sells, the price drops a little, which can push the next one to sell, and so on.

**How far does the price drop?** The code uses the *square-root law* from market research:

> drop = strength × normal daily move × √(shares sold ÷ shares traded on a normal day)

**An example:** a stock normally moves 2% a day, and funds sell 4 normal days' worth of trading. The drop is 2% × √4 = 4%. A fund that expects to gain 3% and pays 0.5% to sell would hold up to a 3.5% drop, so it leaves.

| You can change | Starts at |
|---|---|
| Gain a fund expects by holding | 3% |
| Cost of selling now | 0.5% |
| How hard selling pushes the price | 1, about what research finds |
| How much funds disagree on the gain | ±50% |

**These four are guesses, not facts.** The owners, their positions, the trading volume and the normal daily move are real. Funds with more of their money in a stock are assumed to expect more from it, so they leave last.

**What it can't tell you:** it isn't a forecast. The formula was measured on orders far smaller than all these funds selling together, so large drops are rough. Real funds can't see each other sell, can sell only part of a position, and are not the only owners.

In the Terminal:

```bash
python game.py
python game.py SE
python game.py SE --start "Tiger Global" --gain 5
```

Read more: [the square-root law](https://arxiv.org/html/2502.16246v2) and [how selling by one trader makes others sell](https://www.nber.org/papers/w10755).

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
| Trading volume, splits and security types | [Massive](https://massive.com/docs), free account |
| CUSIP to ticker | [SEC fails-to-deliver files](https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data), used only as a dictionary |

### Trading volume

13F filings have no trading volume. Massive's covers US exchanges plus off-exchange trades, and the code averages the last 20 trading days of the quarter. If a stock split during those days, the earlier days are counted in new shares.

**A lesson from version one.** It added up two free government sources instead. They looked fine for Apple (88% of published volume), but found only about half for Mastercard and nothing for foreign companies or property trusts. `check_crowding.py` now compares five very different stocks with published figures.

Massive's free plan is for personal use. The data it sends stays in `data/`, which Git ignores, so please don't publish it. That includes screenshots showing days to sell, unless Massive's terms allow it.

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
| `game.py` | Rules of the exit game |
| `app.py` | Serves the web app |
| `web/src/` | The web app's React code |
| `web/dist/` | The finished build that `app.py` serves |
| `docs/` | The screenshots on this page |
| `common.py` | Code the scripts share |
| `tests/` | Tests with small made-up filings and prices |

## Built with

[DuckDB](https://duckdb.org/) · [FastAPI](https://fastapi.tiangolo.com/) · [React](https://react.dev/) · [Python](https://www.python.org/) · [HTTPX](https://www.python-httpx.org/) · [pytest](https://pytest.org/)
