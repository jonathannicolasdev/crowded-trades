import { StrictMode, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import Matrix from "./Matrix.jsx";
import Changes from "./Changes.jsx";
import Funds from "./Funds.jsx";
import Details from "./Details.jsx";
import { BROAD, STYLES, day, whole } from "./format.js";
import "./style.css";

const TABS = { matrix: "Who owns what", changes: "What changed", funds: "The funds" };

function App() {
  const [board, setBoard] = useState(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("matrix");
  const [focused, setFocused] = useState(false);
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(null); // { stock } or { fund }

  useEffect(() => {
    fetch("/api/board")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setBoard)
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
    if (!focused) return board.stocks;
    const names = new Set(funds.map((f) => f.fund));
    return board.stocks.filter((s) => s.focused).map((s) => {
      const cells = Object.fromEntries(Object.entries(s.cells).filter(([fund]) => names.has(fund)));
      const count = (status) => Object.values(cells).filter((c) => c[1] === status).length;
      return { ...s, ...s.focused, cells, joined: count("new"), left: count("sold") };
    }).sort((a, b) => a.place - b.place || b.value_usd - a.value_usd);
  }, [board, focused, funds]);
  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? stocks.filter((s) => s.ticker?.toLowerCase().startsWith(q) || s.name.toLowerCase().includes(q)) : stocks;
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
          {tab !== "funds" && (
            <input type="search" value={search} onChange={(e) => setSearch(e.target.value)}
              placeholder="Find a company or ticker" aria-label="Find a company or ticker" />
          )}
          <label className="check">
            <input type="checkbox" checked={focused} onChange={(e) => setFocused(e.target.checked)} />
            Hide funds that own a bit of everything
          </label>
        </div>
        {tab === "matrix" && <Matrix stocks={shown} total={stocks.length} funds={funds} open={setOpen} searching={!!search.trim()} />}
        {tab === "changes" && <Changes stocks={shown} previous={board.previous} open={setOpen} />}
        {tab === "funds" && <Funds funds={funds} open={setOpen} />}
      </main>
      <footer className="wrap">
        <p>
          <b>How the ranking works.</b> Each of the {whole(stocks.length)} stocks held by {board.min_funds} or more funds gets three scores
          from 0 to 100: how many funds own it, how big a position it is for them, and how many joined or left since {day(board.previous)}.
          The crowding score is their average. Counting the three equally is our choice, not a fact.
        </p>
        <p>
          <b>What isn't here yet.</b> Days to sell is left out until its trading volume data is replaced.
          ETFs, warrants and preferred stock aren't ranked, and options are only shown inside a company's details.
        </p>
      </footer>
      {open && <Details item={open} board={board} open={setOpen} close={() => setOpen(null)} />}
    </>
  );
}

createRoot(document.getElementById("root")).render(<StrictMode><App /></StrictMode>);
