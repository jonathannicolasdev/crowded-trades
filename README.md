# 🎯 Crowded Trade Detector

**Which stocks do the same hedge funds own, and what happens if they all want out at once?**

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-1746c7) ![Runs on your computer](https://img.shields.io/badge/runs-on%20your%20computer-1746c7) ![For learning](https://img.shields.io/badge/for-learning%2C%20not%20trading-c2572b)

Picture a full cinema with one small door. It's fine until everyone wants to leave at once. A stock is **crowded** when many funds own it and it would take them a long time to sell.

This project reads the SEC's free filings from 30 hedge funds, ranks stocks by how crowded they are, explains them in plain words, and then tests whether crowding really mattered.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/summary-dark.png">
  <img src="docs/summary-light.png" alt="The Summary page: how many funds own the most crowded stock, how many trading days they would need to sell it, and what changed since last quarter">
</picture>

*Every screenshot here uses made-up companies and funds.*

> **For learning, not trading signals.** These filings leave out short positions and are public up to 45 days after the quarter ends.

## 💡 Did crowded stocks really fall more?

**Mixed.** I compared crowded stocks with similar ones that weren't crowded, from February 2025 to December 2026:

- **On bad days,** crowded stocks did slightly worse. The gap was small, but probably not chance.
- **In the bigger market drops,** they did better as often as they did worse.
- **Days to sell,** the idea I expected to matter most, didn't help on its own.

So crowding is something to know about a stock, not a warning that works by itself. Two years hold only a few drops, so this is a clue, not proof. [How the test works](#-the-past-test)

## 🖼️ What's inside

<table>
<tr>
<td width="50%" valign="top">
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/why-dark.png"><img src="docs/why-light.png" alt="The Look up a stock page, with numbered sources"></picture>
<br><b>Look up a stock</b><br>Type any US company. See which funds own it, and let an AI on your own computer explain the company, with a source for every sentence.
</td>
<td width="50%" valign="top">
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/past-dark.png"><img src="docs/past-light.png" alt="The Past test page, showing how one stock did in each market drop"></picture>
<br><b>Past test</b><br>See how crowded stocks did in real market drops, all together or one at a time.
</td>
</tr>
<tr>
<td width="50%" valign="top">
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/game-dark.png"><img src="docs/game-light.png" alt="The Exit game page, with three numbered steps"></picture>
<br><b>Exit game</b><br>If the funds start selling, is it better to stay or to leave first? Change the assumptions and see.
</td>
<td width="50%" valign="top">
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/shock-dark.png"><img src="docs/shock-light.png" alt="The Bad news view: the fall from the news and the fall added by the funds"></picture>
<br><b>When bad news hits</b><br>See how forced selling could make a fall worse, and who would have to sell first.
</td>
</tr>
<tr>
<td width="50%" valign="top">
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/grid-dark.png"><img src="docs/grid-light.png" alt="A grid of companies and funds"></picture>
<br><b>Who owns what</b><br>Every crowded stock against every fund. Stronger color means a bigger share of that fund.
</td>
<td width="50%" valign="top">
<picture><source media="(prefers-color-scheme: dark)" srcset="docs/changes-dark.png"><img src="docs/changes-light.png" alt="Bars for stocks that funds bought into and sold out of"></picture>
<br><b>What changed</b><br>Where funds bought in or sold out since last quarter.
</td>
</tr>
</table>

*All companies and funds in these pictures are made up.* In the app, click any company or fund for its positions, options, filing dates and a link to each filing on sec.gov.

## 🧩 How it works

```mermaid
flowchart LR
    A["SEC 13F filings<br/>who owns what"] --> D[("DuckDB")]
    B["SEC ticker files<br/>CUSIP to ticker"] --> D
    C["Massive volume<br/>how much trades each day"] --> D
    D --> E["Checks"]
    D --> F["Crowding ranking"]
    F --> H["Exit game"]
    D --> L["Past test"]
    L --> G
    F --> G["Web app"]
    H --> G
    I["Company reports, Schedule 13D<br/>and fund letters"] --> J[("Qdrant")]
    J --> K["AI summary<br/>each sentence checked"]
    K --> G
    style D fill:#1746c7,color:#fff,stroke:#1746c7
    style J fill:#1746c7,color:#fff,stroke:#1746c7
    style F fill:#c2185b,color:#fff,stroke:#c2185b
```

Three rules hold everywhere:

1. **Numbers come from code and DuckDB, never from AI.** The AI only writes words, and a sentence with a number in it is removed.
2. **Every result shows its filing date**, because that is when the public could first see it.
3. **Every report says that short positions are missing.**

## 🚀 Quick start

You need Python 3.11 or newer and a free [Massive](https://massive.com) account for trading volume. The first setup downloads about 250 MB and takes around 15 minutes, mostly waiting.

**1. Get the code**

```bash
git clone https://github.com/jonathannicolasdev/crowded-trades.git
cd crowded-trades
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

**2. Get the data.** The SEC asks programs to say who is calling, so put in your own email. It isn't saved in any file. `market.py` asks for your Massive key, keeps it hidden and doesn't save it.

```bash
export SEC_EMAIL="you@example.com"
python download.py
python build.py
python check.py
python market.py
python check_crowding.py
```

**3. Open the app**

```bash
python app.py
```

It opens <http://localhost:8010>, which only your own computer can reach. Press `Ctrl + C` to stop it. To open it again another day, run `source .venv/bin/activate` in the project folder, then `python app.py`.

### Optional extras

Everything else works without these.

<details>
<summary><b>Explain with AI (needs Docker and Ollama, both free)</b></summary>

Install [Docker](https://www.docker.com/products/docker-desktop/) and [Ollama](https://ollama.com/). Then set it up once:

```bash
docker run -d --name qdrant -p 127.0.0.1:6333:6333 -v qdrant_data:/qdrant/storage qdrant/qdrant:v1.21.0
ollama pull qwen3.5:4b
```

If you already run Qdrant on port 6333, skip the first line. This project keeps its documents in a separate collection called `crowded_trades`.

Then open the app. The first time you look up a company, the app gets its newest reports from the SEC. It asks for your email if you haven't set `SEC_EMAIL`, sends it only to the SEC and forgets it when you stop the app. **Check the SEC for newer reports** replaces old ones.

</details>

<details>
<summary><b>Past test and real worst days (about 2 hours, mostly waiting)</b></summary>

Massive's free plan goes back two years and is slow, so saving the prices takes about 1 hour 45 minutes. You can stop and continue at any time. The filings are 9 files of roughly 100 MB each.

```bash
export SEC_EMAIL="you@example.com"
python save_prices.py
python download.py --sets 9
python build.py
python backtest.py
```

</details>

<details>
<summary><b>When new filings come out</b></summary>

Funds file up to 45 days after each quarter ends, and the SEC publishes the combined data a few weeks later. Then run:

```bash
export SEC_EMAIL="you@example.com"
python download.py
python build.py
python check.py
python market.py
python check_crowding.py
```

If you use the past test, also run `python save_prices.py` and `python backtest.py`. Only the new days are downloaded.

Files you already have are not downloaded again.

</details>

<details>
<summary><b>Use it from the Terminal, or change the funds</b></summary>

These run in the Terminal, from the project folder.

| To | Run |
|---|---|
| See one fund | `python fund.py farallon` |
| See only what was public on a date | `python fund.py farallon --quarter 2026-06-30 --as-of 2026-09-01` |
| See who owns a stock | `python crowd.py --stock KVUE` |
| Rank without the multi-manager and quant funds | `python crowd.py --sort focused` |
| Assume slower selling | `python crowd.py --pace 10` |

**To change the funds,** set `include` to `yes` or `no` in `funds.csv`, then run `build.py` and `check.py` again. To add one, find its CIK with the [SEC company search](https://www.sec.gov/edgar/searchedgar/companysearch). The `style` column is this project's own label, not the SEC's.

**The exit game:**

```bash
python game.py
python game.py SE
python game.py SE --start "Tiger Global" --gain 5
```

</details>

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

Each fund has two choices, a simple version of a bank run:

- **Leave first:** it loses the cost of selling.
- **Stay:** it gets the gain it expects, minus the price drop caused by the funds that sell.

A fund sells only when that is truly better. When one fund sells, the price drops a little, which can push the next one to sell, and so on.

**When bad news hits,** the price falls first. Funds that have lost too much must sell, which pushes the price lower and can force the next funds out.

Results are shown as **share prices**, starting from the newest closing price you have saved. You can type today's price instead.

**This isn't a forecast.** What the funds own, the trading volume and the daily moves are real. What the funds expect and when they must sell are guesses you can change.

<details>
<summary><b>The formula, the assumptions and the limits</b></summary>

**How far does the price drop?** The code uses the *square-root law* from market research:

> drop = strength × normal daily move × √(shares sold ÷ shares traded on a normal day)

**An example:** a stock normally moves 2% a day, and funds sell 4 normal days' worth of trading. The drop is 2% × √4 = 4%. A fund that expects to gain 3% and pays 0.5% to sell would hold up to a 3.5% drop, so it leaves.

| You can change | Starts at |
|---|---|
| Gain a fund expects by holding | 3% |
| Cost of selling now | 0.5% |
| How hard selling pushes the price | 1, about what research finds |
| How much funds disagree on the gain | ±50% |

Funds with more of their money in a stock are assumed to expect more from it, so they leave last.

**What it can't tell you:** it isn't a forecast. The formula was measured on orders far smaller than all these funds selling together, so large drops are rough. Real funds can't see each other sell, can sell only part of a position, and are not the only owners.

**Bad news.** You choose how far the news knocks the price down, or pick one of the stock's real worst days. Loss limits run from half to one and a half times the average you choose. Days like that are rough, so the code uses how much the stock moved in its wildest month. Without the saved prices it assumes twice the normal daily move.

Read more: [the square-root law](https://arxiv.org/html/2502.16246v2) and [how selling by one trader makes others sell](https://www.nber.org/papers/w10755).

</details>

## 💬 Look up a stock

A filing says what a fund owns, never why. So this page collects documents, finds the passages that matter, and lets an AI on your own computer summarise them. This is called RAG.

| Document | What it tells you |
|---|---|
| Schedule 13D | The fund's own reasons. Funds that own over 5% and want to influence a company must file one |
| Fund letters you add | The fund's own view, if it mentions the company |
| The company's annual and quarterly report | What the company does, its plans and its risks. **Not** why a fund bought it |

Most funds never explain a purchase in public. When nothing from the funds is found, the page says their reasons aren't known, and the AI isn't asked to guess.

**The business in numbers** shows sales and profit for up to four years, and the newest quarter next to the same one a year earlier. Code reads them from the [SEC's own data](https://www.sec.gov/search-filings/edgar-application-programming-interfaces). The AI never touches them.

**The AI only reads the chapters that matter.** Each question gets its own part of the report: the business description, the risks, or management's view of the latest results. Accounting notes are left out.

**What stops the AI from making things up?** Code checks each sentence and removes it if it has no source, contains a number, or shares too few words with the passage it cites. The page shows how many were removed. These checks catch many mistakes, **not all**, so open the sources.

<details>
<summary><b>Prepare several stocks, add fund letters, and limits</b></summary>

The first time you look up a company, the app gets its newest reports from the SEC. It asks for your email if you haven't set `SEC_EMAIL`, sends it only to the SEC and forgets it when you stop the app. **Check the SEC for newer reports** replaces old ones.

**To prepare several stocks at once,** use the Terminal:

```bash
export SEC_EMAIL="you@example.com"
python library.py NVDA AAPL
python library.py --top 12
```

**To add fund letters,** put PDF or text files in `letters/`, named with the fund and the date, like `Greenlight 2026-10-20.pdf`. Then run `python library.py --letters`. Git ignores them, because letters usually belong to the fund.

**To try a bigger model,** download it with `ollama pull qwen3.5:9b`. The app uses it as soon as it's there. It is about 7 GB, slower, and needs more memory. To choose any other model, start the app with `AI_MODEL="name" python app.py`.

**Limits:** some reports have no clear chapters, and then the whole report is searched. A few companies have no sales figures in the SEC's data. Only Schedule 13Ds from the last two years are read. Foreign companies file yearly reports but no 10-Q, so their information can be older.

</details>

## 🧪 The past test

When the market dropped, did crowded stocks fall more than similar ones that weren't crowded?

1. Each quarter, it waits until the funds have filed, then ranks the stocks using **only what was public that day**.
2. The top 10% count as crowded. Each is matched with up to 3 stocks that aren't crowded but moved with the same industry, and had a similar size, sensitivity to the market, daily wobble and recent run.
3. It compares both groups on bad days (the market falls 1.5% or more) and in each drop of 5% or more from a high.

**The answer follows a rule.** It says "yes" only if chance is an unlikely explanation for the gap on bad days, **and** crowded stocks did worse in most of the bigger drops. These choices were fixed before seeing a real result. Five other versions are shown too, so you can see if the answer depends on them.

**How we know the test works:** on 60 simulated markets without a crowding effect, it wrongly said "yes" twice. When a real effect was built in, it found it in 13 of 15.

**Limits:** two years hold only a few drops. The funds were picked today, so they are ones that did well enough to still be here. Industries are guessed from how a stock moved, and dividends aren't counted.

**You can also check one stock.** It shows whether the stock was crowded *at that time* and how it did against similar ones. One stock is a story, not a test.

## ⚠️ Good to know

- Short positions are missing, and so are options a fund has sold. A fund that looks bullish may be hedged.
- Holdings are a snapshot of the quarter's last day. Funds may have sold since.
- An option's value is that of the shares it covers, not what the fund paid.
- Funds can keep some positions confidential and reveal them months later.
- Two share classes of one company, like GOOG and GOOGL, are ranked separately.
- The SEC publishes filings as sent, mistakes included.

## 📚 More details

<details>
<summary><b>How amendments and options are handled</b></summary>

| Situation | What the code does |
|---|---|
| Restatement | Replaces everything filed before it for that quarter |
| "New holdings" amendment | Adds its rows to the full report, from its own filing date |
| Amendment whose original isn't loaded | Leaves it out, because it is only part of the portfolio |
| Amendment with no type | Leaves it out and warns you |
| Puts, calls and convertible debt | Kept apart from shares |
| Values filed before January 3, 2023 | Multiplied by 1,000, because they were filed in thousands |

**Why this matters:** in November 2026, Farallon amended its June report to reveal three positions it had kept confidential, worth $1.4 billion. The `--as-of` option keeps them hidden until the day they became public.

</details>

<details>
<summary><b>Where the data comes from, and a lesson learned</b></summary>

| Data | Source |
|---|---|
| Holdings | [SEC Form 13F data sets](https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets) |
| Trading volume, splits and security types | [Massive](https://massive.com/docs), free account |
| CUSIP to ticker | [SEC fails-to-deliver files](https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data), used only as a dictionary |
| Company reports and Schedule 13D | [SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), at most 5 requests a second |
| Fund letters | Files you add yourself |

### Trading volume

13F filings have no trading volume. Massive's covers US exchanges plus off-exchange trades, and the code averages the last 20 trading days of the quarter. If a stock split during those days, the earlier days are counted in new shares.

**A lesson from version one.** It added up two free government sources instead. They looked fine for Apple (88% of published volume), but found only about half for Mastercard and nothing for foreign companies or property trusts. `check_crowding.py` now compares five very different stocks with published figures.

Massive's free plan is for personal use. The data it sends stays in `data/`, which Git ignores, so please don't publish it. That includes screenshots showing days to sell, unless Massive's terms allow it.

</details>

<details>
<summary><b>What each file does</b></summary>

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
| `library.py` | Collects documents and searches them |
| `figures.py` | Reads a company's sales and profit from SEC data |
| `explain.py` | Asks the AI and checks every sentence |
| `letters/` | Your fund letters, never uploaded |
| `save_prices.py` | Saves two years of daily prices |
| `backtest.py`, `backtest.sql` | The past test |
| `prices.py` | Finds each stock's worst days and wildest month |
| `app.py` | Serves the web app |
| `web/src/` | The web app's React code |
| `web/dist/` | The finished build that `app.py` serves |
| `docs/` | The screenshots on this page |
| `common.py` | Code the scripts share |
| `tests/` | Tests with small made-up filings and prices |

</details>

<details>
<summary><b>Change the web app</b></summary>

The page is built with React. The finished build is included, so you don't need Node to run it. To change it, install [Node](https://nodejs.org/), then:

```bash
cd web
npm install
npm run build
```

Run the tests with `python -m pytest`.

</details>

## Built with

[DuckDB](https://duckdb.org/) · [FastAPI](https://fastapi.tiangolo.com/) · [Qdrant](https://qdrant.tech/) · [FastEmbed](https://github.com/qdrant/fastembed) · [Ollama](https://ollama.com/) · [React](https://react.dev/) · [Python](https://www.python.org/) · [HTTPX](https://www.python-httpx.org/) · [pytest](https://pytest.org/)
