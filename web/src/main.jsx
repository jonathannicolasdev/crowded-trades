import { StrictMode, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import Summary from "./Summary.jsx";
import Matrix from "./Matrix.jsx";
import Pace from "./Pace.jsx";
import Game from "./Game.jsx";
import PastTest from "./PastTest.jsx";
import Look from "./Look.jsx";
import Changes from "./Changes.jsx";
import Funds from "./Funds.jsx";
import Details from "./Details.jsx";
import { BROAD, STYLES, day, niceName, whole } from "./format.js";
import "./style.css";

const TABS = { summary: "Summary", look: "Look up a stock", matrix: "Who owns what", changes: "What changed", funds: "The funds", game: "Exit game", past: "Past test" };

function App() {
  const [board, setBoard] = useState(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("summary");
  const [focused, setFocused] = useState(false);
  const [search, setSearch] = useState("");
  const [pace, setPace] = useState(20);
  const [open, setOpen] = useState(null); // { stock } or { fund }
  const [played, setPlayed] = useState(null); // the stock to start the exit game with
  const [asked, setAsked] = useState(null); // the ticker to look up

  useEffect(() => {
    fetch("/api/board")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((b) => setBoard({ ...b, stocks: b.stocks.map((s) => ({ ...s, filed_name: s.name, name: niceName(s.name, s.ticker) })) }))
      .catch(() => setError("The data didn't load. Check that python app.py is still running, then refresh this page."));
  }, []);

  // One list of funds and stocks for every tab. "Focused" swaps in the numbers worked out without the broad funds.
  const funds = useMemo(
    () => (board?.funds ?? [])
      .filter((f) => !focused || !BROAD.includes(f.style))
      .sort((a, b) => STYLES.indexOf(a.style) - STYLES.indexOf(b.style) || a.fund.localeCompare(b.fund)),
    [board, focused]);
  const stocks = useMemo(() => {
    if (!board) return [];
    // Days to sell simply scales with the pace, so changing it never changes the ranking.
    const paced = (s) => ({ ...s, days_to_sell: (s.days_to_sell * board.pace * 100) / pace });
    if (!focused) return board.stocks.map(paced);
    const names = new Set(funds.map((f) => f.fund));
    return board.stocks.filter((s) => s.focused).map((s) => {
      const cells = Object.fromEntries(Object.entries(s.cells).filter(([fund]) => names.has(fund)));
      const count = (status) => Object.values(cells).filter((c) => c[1] === status).length;
      return { ...paced({ ...s, ...s.focused }), cells, joined: count("new"), left: count("sold") };
    }).sort((a, b) => a.place - b.place || b.value_usd - a.value_usd);
  }, [board, focused, funds, pace]);
  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? stocks.filter((s) => s.ticker?.toLowerCase().startsWith(q) || `${s.name} ${s.filed_name}`.toLowerCase().includes(q)) : stocks;
  }, [stocks, search]);

  if (error) return <p className="message" role="alert">{error}</p>;
  if (!board) return <p className="message">Loading the filings…</p>;
  const filed = board.funds.map((f) => f.filed).sort();

  return (
    <>
      <header>
        <div className="wrap">
          <h1>Which stocks do the same hedge funds own?</h1>
          <p>
            When many funds own the same stock, they can all rush for the exit at once. The more owners, and the longer they
            need to sell, the more crowded it is.
          </p>
          <p className="dates">
            What {board.funds.length} funds held on <b>{day(board.quarter)}</b>. The public first saw this{" "}
            {filed[0] === filed.at(-1) ? <>on <b>{day(filed[0])}</b></> : <>between <b>{day(filed[0])}</b> and <b>{day(filed.at(-1))}</b></>}, when the funds filed.
          </p>
        </div>
      </header>
      <div className="notice">
        <p className="wrap">
          <b>Short positions are missing.</b> Filings leave them out, so a fund that looks bullish here may be hedged.
          For learning, not a trading signal.
        </p>
      </div>
      <main className="wrap">
        <div className="controls">
          <nav aria-label="Views">
            {Object.entries(TABS).map(([key, name]) => (
              <button key={key} aria-current={tab === key ? "page" : undefined} onClick={() => setTab(key)}>{name}</button>
            ))}
          </nav>
          {tab !== "funds" && tab !== "look" && tab !== "past" && (
            <input type="search" value={search} onChange={(e) => setSearch(e.target.value)}
              placeholder="Find a company or ticker" aria-label="Find a company or ticker" />
          )}
          {tab !== "look" && tab !== "past" && <label className="check">
            <input type="checkbox" checked={focused} onChange={(e) => setFocused(e.target.checked)} />
            Hide funds that own a bit of everything
          </label>}
          {tab === "matrix" && (
            <label className="check">
              Funds can be <Pace pace={pace} setPace={setPace} /> of a day's trading
            </label>
          )}
        </div>
        {tab === "summary" && (
          <Summary stocks={shown} total={stocks.length} funds={funds} previous={board.previous} pace={pace} setPace={setPace}
            open={setOpen} showGrid={() => setTab("matrix")} />
        )}
        {tab === "matrix" && <Matrix stocks={shown} total={stocks.length} funds={funds} open={setOpen} searching={!!search.trim()} />}
        {tab === "changes" && <Changes stocks={shown} previous={board.previous} open={setOpen} />}
        {tab === "game" && <Game stocks={shown} focused={focused} open={setOpen} first={played} quarter={board.quarter} />}
        {tab === "look" && <Look board={board} pace={pace} picked={asked} setPicked={setAsked} open={setOpen}
          play={(cusip) => { setFocused(false); setSearch(""); setPlayed(cusip); setTab("game"); window.scrollTo(0, 0); }} />}
        {tab === "past" && <PastTest />}
        {tab === "funds" && <Funds funds={funds} open={setOpen} />}
      </main>
      <footer className="wrap">
        <p>
          <b>How the ranking works.</b> Each of the {whole(stocks.length)} stocks held by {board.min_funds} or more funds gets four scores
          from 0 to 100: how many funds own it, how big a position it is for them, how many days they would need to sell, and how many joined or left since {day(board.previous)}.
          The crowding score is their average. Counting the four equally is our choice, not a fact.
        </p>
        <p>
          <b>Days to sell</b> assumes the owners all sell at once, and that together they can be {pace}% of a normal day's trading.
          That percentage is an assumption, and in a panic both volume and price would be different. Volume is the average of the
          quarter's last 20 trading days, from Massive.
        </p>
        <p>
          <b>What's left out.</b> ETFs, warrants and preferred stock aren't ranked, and options are only shown inside a company's details.
          {board.left_out.length > 0 && ` No volume was found for ${board.left_out.length} stocks: ${board.left_out.slice(0, 6).join(", ")}${board.left_out.length > 6 ? " and others" : ""}.`}
        </p>
      </footer>
      {open && <Details item={open} board={board} pace={pace} open={setOpen} close={() => setOpen(null)}
        why={(ticker) => { setOpen(null); setAsked(ticker); setTab("look"); window.scrollTo(0, 0); }} />}
    </>
  );
}

createRoot(document.getElementById("root")).render(<StrictMode><App /></StrictMode>);
