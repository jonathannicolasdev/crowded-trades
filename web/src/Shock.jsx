import { useState } from "react";
import { day, percent, shortFund, usd } from "./format.js";
import { useJson } from "./useJson.js";

const count = (n) => `${n} fund${n === 1 ? "" : "s"}`;

// Bad news first, then the selling it forces. The math is in game.py.
export default function Shock({ stock, focused, strength, quarter, price }) {
  const [news, setNews] = useState(10);
  const [limit, setLimit] = useState(15);
  const { data, failed } = useJson(`/api/shock/${stock.cusip}?${new URLSearchParams({ news, limit, strength, focused })}`);
  if (failed) return <p role="alert">There isn't enough price data to play this one. Pick another stock.</p>;
  if (!data) return <p>Working it out…</p>;
  const { moves, history } = data;
  const at = (fall) => usd(price * (1 - fall)); // the price after a fall
  const scale = Math.max(data.total, 0.2);
  return (
    <>
      <h2>If bad news takes {stock.name} from {usd(price)} to {at(data.news)}, it could end up at <em className="exit">{at(data.total)}</em></h2>
      <p className="answer">{data.forced === 0
        ? <><b>The crowd adds nothing here.</b> The price stays down {usd(price * data.total)}, or {percent(data.total)}. The fall is too small to force any of the {data.owners} funds to sell.</>
        : <><b>The crowd takes off another {usd(price * data.crowd)} per share.</b> In total that's {usd(price * data.total)} less, or {percent(data.total)}. The fall forces {data.forced === data.owners ? `all ${data.owners}` : `${data.forced} of ${data.owners}`} funds to sell, which pushes the price down more.</>}</p>

      <div className="split" role="img" aria-label={`${percent(data.news)} from the news and ${percent(data.crowd)} from the crowd`}>
        <i className="news" style={{ width: `${(data.news / scale) * 100}%` }} /><i className="crowd" style={{ width: `${(data.crowd / scale) * 100}%` }} />
      </div>
      <p className="split-key"><span><i className="news" />The news: <b>−{usd(price * data.news)}</b></span><span><i className="crowd" />Added by these funds: <b>−{usd(price * data.crowd)}</b></span></p>

      <div className="pair-sliders">
        <label><span>How bad is the news?<b>−{usd(price * data.news)} ({percent(data.news)})</b></span>
          <input type="range" min="0" max="50" step="0.5" value={news} onChange={(e) => setNews(Number(e.target.value))} /></label>
        <label><span>When must an average fund sell?<b>at {at(limit / 100)} (−{limit}%)</b></span>
          <input type="range" min="5" max="50" step="1" value={limit} onChange={(e) => setLimit(Number(e.target.value))} /></label>
      </div>

      {history ? <>
        <h3 className="step">Or try one of its real worst days</h3>
        <div className="chips">{history.worst.map((w) => {
          const value = Math.round(w.fall * 1000) / 10;
          return <button key={w.day} aria-pressed={news === value} onClick={() => setNews(value)}>{day(w.day)} <small>−{percent(w.fall)}</small></button>;
        })}</div>
        <p className="hint">Its biggest one-day falls between {day(history.first)} and {day(history.last)}, in percent because the price was different then. Pick one to see it at today's price. A real fall already includes whatever the funds sold that day, so using one here counts some of that twice.</p>
      </> : <p className="hint">To see this stock's real worst days here, run <code>python save_prices.py</code> in Terminal, then start the app again.</p>}

      <h3 className="step">What happens, in order</h3>
      <ol className="chain">
        <li><b>The news</b><span>The price falls before any of these funds react</span><em>{at(data.news)}</em></li>
        {data.rounds.map((r, i) => <li key={i}><b>{i ? `Then ${count(r.funds.length)} more` : `${count(r.funds.length)} must sell`}</b><span>{r.funds.map(shortFund).join(", ")}</span><em>{at(r.total)}</em></li>)}
        <li className="end"><b>{data.holding.length ? `${count(data.holding.length)} can stay` : "Nobody is left"}</b><span>{data.holding.length ? data.holding.map(shortFund).join(", ") : "Every fund had to sell"}</span></li>
      </ol>

      {data.crowd > 0.2 && <p className="caution"><b>Read a drop this big as "very large", not as an exact number.</b> The price formula was measured on much smaller sales.</p>}
      <p className="caution"><b>This shows what could happen if the news comes. It can't tell you when it will, or what it will be.</b> You choose how bad it is.</p>
      <details className="fold"><summary>How is this worked out?</summary>
        <p><b>Loss limits.</b> Many funds must cut a position once it loses too much. They don't publish when, so you set the average. Here the limits run from {percent(data.limit / 2)} to {percent(data.limit * 1.5)}. Funds with more of their money in the stock are assumed to reach theirs first, because the fall hurts them more.</p>
        <p><b>The price drop.</b> It uses the same square-root law as the other view, but days like this are never calm. So a normal day is taken as {percent(moves.rough)} instead of {percent(moves.calm)}.{" "}
          {moves.first ? `That is how much ${stock.name} moved in its roughest month, ${day(moves.first)} to ${day(moves.last)}.` : "That is twice the calm value, which is a guess until you save the real prices."}</p>
        <p><b>Adding them up.</b> The funds push down a price that has already fallen, so the two parts are combined, not simply added.</p>
        <p><b>What's missing.</b> Most of the stock belongs to other investors. If they panic too, count that as part of the news. Holdings are from {day(quarter)}, and some funds may have sold since.</p>
      </details>
    </>
  );
}
