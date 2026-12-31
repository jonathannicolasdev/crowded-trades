import { useRef, useState } from "react";
import Pace from "./Pace.jsx";
import { day, days, duration, percent, shortFund, whole } from "./format.js";

const LISTED = 12;
const MOST_BLOCKS = 130; // about half a year of trading days
const join = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);
const some = (names) => (names.length > 4 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : join(names));

function Story({ stock, funds, total, previous, pace, setPace, open }) {
  const held = funds.filter((f) => stock.cells[f.fund]?.[0] != null);
  const biggest = [...held].sort((a, b) => stock.cells[b.fund][0] - stock.cells[a.fund][0]).slice(0, 4);
  const largest = stock.cells[biggest[0].fund][0];
  const named = (status) => funds.filter((f) => stock.cells[f.fund]?.[1] === status).map((f) => shortFund(f.fund));
  const bought = named("new"), sold = named("sold");
  const blocks = Math.min(Math.ceil(stock.days_to_sell), MOST_BLOCKS);
  const weeks = Array.from({ length: Math.ceil(blocks / 5) }, (_, i) => Math.min(5, blocks - i * 5));

  return (
    <article className="story" aria-live="polite">
      <p className="sub">{stock.ticker} · {stock.place === 1 ? "the most crowded" : `number ${whole(stock.place)}`} of {whole(total)} stocks</p>
      <h2><em>{held.length} of {funds.length}</em> funds own {stock.name}</h2>
      <div className="strip" aria-hidden="true">
        {funds.map((_, i) => <i key={i} className={i < held.length ? "on" : ""} />)}
      </div>

      <h2><em className="exit">{stock.days_to_sell < 1 ? "Less than a day" : `${days(stock.days_to_sell)} trading days`}</em> for them all to sell</h2>
      <p>
        {stock.days_to_sell >= 5 && <>That's {duration(stock.days_to_sell)}. </>}
        It assumes that together they can be <Pace pace={pace} setPace={setPace} /> of a normal day's trading. Selling faster would push the price down harder.
      </p>
      <div className="weeks" aria-hidden="true">
        {weeks.map((n, i) => <span key={i}>{Array.from({ length: n }, (_, j) => <i key={j} />)}</span>)}
        {stock.days_to_sell > MOST_BLOCKS && <b>and {whole(Math.ceil(stock.days_to_sell) - MOST_BLOCKS)} more</b>}
      </div>
      <p className="hint">Each block is one trading day, five to a week.</p>

      <div className="pair">
        <section>
          <h3>Who it matters to most</h3>
          <ul className="bars">
            {biggest.map((f) => (
              <li key={f.fund}>
                <span>{shortFund(f.fund)}</span>
                <i style={{ width: `${(stock.cells[f.fund][0] / largest) * 100}%` }} />
                <b>{percent(stock.cells[f.fund][0], stock.cells[f.fund][0] < 0.001 ? 2 : 1)}</b>
              </li>
            ))}
          </ul>
          <p className="hint">Share of everything that fund reported in shares.</p>
        </section>
        <section>
          <h3>{previous ? `Since ${day(previous)}` : "What changed"}</h3>
          {!previous ? <p>There is no earlier quarter loaded.</p> : <>
            <p>{bought.length ? <><b className="came">{bought.length} bought in:</b> {some(bought)}.</> : "No new funds bought in."}</p>
            <p>{sold.length ? <><b className="went">{sold.length} sold out:</b> {some(sold)}.</> : "None sold out."}</p>
          </>}
        </section>
      </div>
      <button className="main" onClick={() => open({ stock: stock.cusip })}>See every owner and the filings</button>
    </article>
  );
}

export default function Summary({ stocks, total, funds, previous, pace, setPace, open, showGrid }) {
  const [picked, setPicked] = useState(null);
  const top = useRef(null);
  const pick = (cusip) => {
    setPicked(cusip);
    if (window.innerWidth <= 900) top.current.scrollIntoView(); // on a phone the story sits above the list
  };
  const listed = stocks.slice(0, LISTED);
  const stock = listed.find((s) => s.cusip === picked) ?? listed[0];
  if (!stock) return <p className="empty">No match. Only stocks held by 3 or more of these funds are listed.</p>;
  return (
    <div className="summary" ref={top}>
      <section className="ranking">
        <h2>Most crowded stocks</h2>
        <p className="hint">Pick one to see why.</p>
        <ol>
          {listed.map((s) => (
            <li key={s.cusip}>
              <button aria-pressed={s === stock} onClick={() => pick(s.cusip)}>
                <span className="place">{s.place}</span>
                <span className="who"><b>{s.name}</b><small>{s.funds} funds · {days(s.days_to_sell)} days to sell</small></span>
              </button>
            </li>
          ))}
        </ol>
        <button className="link" onClick={showGrid}>See all {whole(total)} in the grid</button>
      </section>
      <Story stock={stock} funds={funds} total={total} previous={previous} pace={pace} setPace={setPace} open={open} />
    </div>
  );
}
