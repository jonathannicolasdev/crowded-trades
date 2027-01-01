import { useEffect, useMemo, useState } from "react";
import { day, days, percent, shortFund, usd } from "./format.js";
import Shock from "./Shock.jsx";
import { useJson } from "./useJson.js";

const DEFAULTS = { gain: 3, cost: 0.5, strength: 1, spread: 50 };
const SLIDERS = [
  ["gain", "Gain a fund expects by holding", 0, 15, 0.5, (v, price) => `${usd((price * v) / 100)} (${v}%)`],
  ["cost", "Cost of selling now", 0, 5, 0.25, (v, price) => `${usd((price * v) / 100)} (${v}%)`],
  ["strength", "How hard selling pushes the price", 0.5, 4, 0.25, (v) => (v === 1 ? "normal" : `${v}× normal`)],
  ["spread", "How much funds disagree on the gain", 0, 100, 10, (v) => (v === 0 ? "not at all" : `±${v}%`)],
];
const LISTED = 12;
const month = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

const W = 640, H = 270, L = 60, R = 104, T = 14, B = 44;

function Chart({ game, price }) {
  const [at, setAt] = useState(null);
  const worth = (v) => price * (1 + v); // what one share ends up being worth
  const curve = game.curve.map((p) => ({ sold: p.sold, hold: worth(p.hold), sell: worth(p.sell) }));
  const values = [...curve.flatMap((p) => [p.hold, p.sell]), price];
  const top = Math.max(...values), low = Math.min(...values), room = (top - low) * 0.1 || price * 0.01;
  const x = (v) => L + v * (W - L - R);
  const y = (v) => T + ((top + room - v) / (top - low + 2 * room)) * (H - T - B);
  const path = (key) => curve.map((p, i) => `${i ? "L" : "M"}${x(p.sold).toFixed(1)},${y(p[key]).toFixed(1)}`).join("");
  const size = 10 ** Math.floor(Math.log10((top - low || price) / 5)); // round steps: 1, 2 or 5 and their tens
  const gap = [1, 2, 5, 10].map((n) => n * size).find((g) => (top - low) / g <= 5) ?? 10 * size;
  const ticks = []; for (let v = Math.ceil(low / gap); v * gap <= top; v++) ticks.push(v * gap);
  const end = curve.at(-1);
  const apart = Math.abs(y(end.hold) - y(end.sell)) < 20 ? (y(end.hold) > y(end.sell) ? 12 : -12) : 0;
  const point = at == null ? null : curve[at];
  const move = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    const v = (((e.clientX - box.left) / box.width) * W - L) / (W - L - R);
    setAt(v < -0.02 || v > 1.02 ? null : Math.round(Math.min(1, Math.max(0, v)) * (curve.length - 1)));
  };
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" onMouseMove={move} onMouseLeave={() => setAt(null)}
        aria-label={game.tip == null ? "Staying is better than leaving, however many shares are sold" : `Staying becomes worse than leaving once ${percent(game.tip, 0)} of the shares are sold`}>
        {game.tip != null && <rect className="danger" x={x(game.tip)} y={T} width={x(1) - x(game.tip)} height={H - T - B} />}
        {ticks.map((v) => <g key={v}><line className="grid" x1={L} x2={x(1)} y1={y(v)} y2={y(v)} /><text x={L - 8} y={y(v) + 4} textAnchor="end">{gap >= 1 ? `$${Math.round(v).toLocaleString("en-US")}` : usd(v)}</text></g>)}
        <line className="zero" x1={L} x2={x(1)} y1={y(price)} y2={y(price)} />
        {[0, 0.25, 0.5, 0.75, 1].map((v) => <text key={v} x={x(v)} y={H - B + 18} textAnchor="middle">{percent(v, 0)}</text>)}
        <text x={x(0.5)} y={H - 6} textAnchor="middle">Share of these funds' stock already sold</text>
        <path className="sell" d={path("sell")} /><path className="hold" d={path("hold")} />
        <text className="name" x={x(1) + 9} y={y(end.hold) + 4 + apart}>Stay</text><text className="name" x={x(1) + 9} y={y(end.sell) + 4 - apart}>Leave first</text>
        {game.tip != null && <circle cx={x(game.tip)} cy={y(worth(-game.cost))} r="6" />}
        {point && <line className="cursor" x1={x(point.sold)} x2={x(point.sold)} y1={T} y2={H - B} />}
      </svg>
      <figcaption>
        {point ? <><b>{percent(point.sold, 0)} sold:</b> a share is worth {usd(point.hold)} if you stay, and {usd(point.sell)} if you left first.</>
          : `What one share ends up being worth to an average fund. The thin white or dark line is the price now, ${usd(price)}. Point at the chart to see the numbers.`}
      </figcaption>
    </figure>
  );
}

export default function Game({ stocks, focused, open, first, quarter }) {
  const [rules, setRules] = useState(DEFAULTS);
  const [picked, setPicked] = useState(first);
  const [start, setStart] = useState(null); // null = the biggest owner
  const [all, setAll] = useState(false);
  const [typed, setTyped] = useState({}); // prices you typed yourself, by stock
  const [view, setView] = useState("leave"); // leave, or shock
  const [market, setMarket] = useState("calm");
  const listed = stocks.slice(0, LISTED);
  const stock = stocks.find((s) => s.cusip === picked) ?? listed[0];
  const query = useMemo(() => new URLSearchParams({ ...rules, focused, market }).toString(), [rules, focused, market]);
  const chosen = start == null ? "" : start.length ? start.map((f) => `&start=${encodeURIComponent(f)}`).join("") : "&start=";
  const { data: game, failed } = useJson(stock && `/api/game/${stock.cusip}?${query}${chosen}`);
  const { data: board } = useJson(`/api/games?${query}`);
  useEffect(() => setStart(null), [stock?.cusip, focused]);
  if (!stock) return <p className="empty">No match. Only stocks held by 3 or more of these funds are listed.</p>;

  const ready = game && game.cusip === stock.cusip;
  const pick = (cusip) => { setPicked(cusip); document.querySelector(".game").scrollIntoView(); };
  const starters = ready ? game.rounds[0].funds : [];
  const toggle = (fund) => setStart(starters.includes(fund) ? starters.filter((f) => f !== fund) : [...starters, fund]);
  const followers = ready ? game.rounds.slice(1).reduce((n, r) => n + r.funds.length, 0) : 0;
  const last = ready && game.rounds.at(-1);
  const known = ready ? game.price : null;
  const mine = Number(typed[stock.cusip]);
  const price = mine > 0 ? mine : known?.close ?? 100;
  const end = ready && game.curve.at(-1); // what each choice is worth once all the funds have sold

  return (
    <>
      <p className="how">
        <b>What if these funds all rushed out of a stock?</b> Think of a cinema with one small door: if you expect a rush, you may want to leave first.
        Pick a stock to see how big the rush could be.
      </p>
      <div className="summary game">
        <section className="ranking">
          <h2>1. Pick a stock</h2>
          <ol className="short">
            {(listed.includes(stock) ? listed : [stock, ...listed]).map((s) => (
              <li key={s.cusip}><button aria-pressed={s === stock} onClick={() => setPicked(s.cusip)}><span className="place">{s.place}</span><span className="who"><b>{s.name}</b></span></button></li>
            ))}
          </ol>
          <h2>2. Set the assumptions</h2>
          <div className="sliders">
            <label className="price"><span>Price of one share now, in dollars</span>
              <input type="number" min="0.01" step="0.01" inputMode="decimal" value={typed[stock.cusip] ?? price.toFixed(2)} onChange={(e) => setTyped({ ...typed, [stock.cusip]: e.target.value })} />
              <small>{mine > 0 && mine.toFixed(2) !== known?.close.toFixed(2) ? <>Your own price. <button type="button" className="link" onClick={() => setTyped({ ...typed, [stock.cusip]: undefined })}>Undo</button></>
                : known ? `Closing price on ${day(known.day)}. Type today's price if it has changed.` : "We have no saved price, so this is only an example. Type the real one."}</small></label>
            {view === "leave" && <fieldset className="switch"><legend>What kind of market is it?</legend>
              {[["calm", "Calm"], ["rough", "Rough"]].map(([k, label]) => <button key={k} type="button" aria-pressed={market === k} onClick={() => setMarket(k)}>{label}</button>)}
            </fieldset>}
            {SLIDERS.filter(([key]) => view === "leave" || key === "strength").map(([key, label, min, max, step, show]) => (
              <label key={key}><span>{label}<b>{show(rules[key], price)}</b></span>
                <input type="range" min={min} max={max} step={step} value={rules[key]} onChange={(e) => setRules({ ...rules, [key]: Number(e.target.value) })} /></label>
            ))}
            <button className="link" onClick={() => { setRules(DEFAULTS); setMarket("calm"); setTyped({}); }}>Back to the starting values</button>
            <p className="hint">These are guesses, not facts. No filing says what a fund expects or when it must sell.</p>
          </div>
        </section>

        <article className="story" aria-live="polite">
          <div className="views" role="group" aria-label="What happens?">
            <button aria-pressed={view === "leave"} onClick={() => setView("leave")}>The funds leave</button>
            <button aria-pressed={view === "shock"} onClick={() => setView("shock")}>Bad news hits</button>
          </div>
          <p className="sub">{stock.ticker} · {stock.name}</p>
          {view === "shock" ? <Shock key={stock.cusip} stock={stock} focused={focused} strength={rules.strength} quarter={quarter} price={price} /> : <>
          {failed && <p role="alert">There isn't enough price data to play this one. Pick another stock.</p>}
          {!ready && !failed && <p>Working it out…</p>}
          {ready && !failed && <>
            <h2>If all {game.owners.length} funds sold, that alone could push a share from {usd(price)} to about <em className="exit">{usd(price * (1 - game.full_drop))}</em></h2>
            <p className="answer">That's <b>{usd(price * game.full_drop)} less per share</b>, or {percent(game.full_drop)}. {game.tip == null
              ? <><b>Their selling wouldn't be a good reason to leave.</b> Staying still works out better in this example.</>
              : <><b>That could be a reason to leave early.</b> Once {game.tip < 0.01 ? "under 1%" : `about ${percent(game.tip, 0)}`} of their stock is sold, leaving works out better in this example.</>}</p>

            <ol className="steps">
              <li>
                <h3>How much do they hold?</h3>
                <p>As much {stock.name} as normally trades in <b>{game.total / game.adv < 1 ? `${(game.total / game.adv).toFixed(1)} of a day` : `${days(game.total / game.adv)} days`}</b>, counting everyone who buys and sells.{" "}
                  {game.total / game.adv < 1 ? "That's little, so the market could absorb it quite easily." : game.total / game.adv < 5 ? "Buyers would notice that much stock for sale." : "That's a lot of stock looking for buyers at the same time."}</p>
              </li>
              <li>
                <h3>What would that do to the price?</h3>
                <p>Push it from {usd(price)} to about <b>{usd(price * (1 - game.full_drop))}</b>, down {usd(price * game.full_drop)}. {market === "calm"
                  ? <>In a calm month like {month(quarter)}, the price moves about {usd(price * game.move)} on a normal day, so this is </>
                  : game.moves.first ? <>In its roughest month, {day(game.moves.first)} to {day(game.moves.last)}, the price moved about {percent(game.move)} on a normal day, which is {usd(price * game.move)} at this price, so this is </>
                    : <>In a rough market we assume it moves {usd(price * game.move)} on a normal day, twice as much as in {month(quarter)}, so this is </>}
                  {game.full_drop <= game.move ? "no bigger than a normal day" : `like ${(game.full_drop / game.move).toFixed(1)} normal days at once, all downward`}.</p>
              </li>
              <li>
                <h3>So is it better to stay or to leave first?</h3>
                <table className="compared"><tbody>
                  <tr><th scope="row">Stay while the others sell</th><td>{usd(price)} + {usd(price * game.gain)} hoped-for gain − {usd(price * game.full_drop)} drop</td><td><b>{usd(price * (1 + end.hold))}</b></td></tr>
                  <tr><th scope="row">Leave first</th><td>{usd(price)} − {usd(price * game.cost)} cost of selling</td><td><b>{usd(price * (1 + end.sell))}</b></td></tr>
                </tbody></table>
                <p>{end.hold >= end.sell ? "Staying" : "Leaving"} comes out ahead by <b>{usd(price * Math.abs(end.hold - end.sell))} per share</b>. {game.needed_gain === 0
                  ? "The drop is smaller than the cost of selling, so this holds even for a fund that expects no gain."
                  : <>It depends on the gain you assumed: staying only wins if a fund expects to gain <b>more than {usd(price * game.needed_gain)}</b> per share ({percent(game.needed_gain)}).</>}</p>
              </li>
            </ol>
            <p className="caution"><b>This isn't how far the stock can fall, and it isn't advice.</b> It only counts these funds selling. Bad results or a falling market can push it down much more.{" "}
              <button className="link" onClick={() => setView("shock")}>See what happens when bad news hits</button></p>

            <h3 className="step">The same thing, step by step</h3>
            <p>Read it from left to right, as more and more of their stock is sold. {game.tip == null
              ? "The blue line stays above the orange one, so staying is better all the way."
              : "Where the blue line drops below the orange one, leaving becomes the better choice."}</p>
            <Chart game={game} price={price} />
            <details className="fold"><summary>Where do these numbers come from?</summary>
              <p>The price drop uses a rule from market research, called the square-root law:</p>
              <p className="formula">{percent(game.move)} normal daily move × √{(game.total / game.adv).toFixed(1)} days of trading{rules.strength === 1 ? "" : ` × ${rules.strength}`} ≈ {percent(game.full_drop)} drop</p>
              <p>{percent(game.full_drop)} of {usd(price)} is {usd(price * game.full_drop)}. The formula works in percentages, so it fits a $10 stock as well as a $1,000 one.</p>
              <p>The square root means that selling four times as much only doubles the drop. The daily move and the trading come from real prices. How many shares the funds hold comes from their filings. The gain and the cost are your assumptions on the left.</p>
            </details>

            <h3 className="step">3. Who sells first? <small>Click to change</small></h3>
            <div className="chips">
              {game.owners.map((o) => (
                <button key={o.fund} aria-pressed={starters.includes(o.fund)} onClick={() => toggle(o.fund)}>{shortFund(o.fund)} <small>{percent(o.share, 0)}</small></button>
              ))}
            </div>
            <p className="hint">Orange funds sell first. The number is how much of the group's stock a fund holds.</p>

            <h3 className="step">Would the others follow?</h3>
            {!starters.length ? <p>Nobody sells, so the price doesn't fall and nobody has a reason to leave.</p> : (
              <ol className="chain">
                {game.rounds.map((r, i) => (
                  <li key={i}><b>{i ? `Then ${r.funds.length} follow${r.funds.length === 1 ? "s" : ""}` : `${plural(r.funds.length, "fund")} sell${r.funds.length === 1 ? "s" : ""}`}</b>
                    <span>{r.funds.map(shortFund).join(", ")}</span><em>price {usd(price * (1 - r.drop))}</em></li>
                ))}
                <li className="end"><b>{game.holding.length ? `${game.holding.length} still hold${game.holding.length === 1 ? "s" : ""}` : "Nobody is left"}</b><span>{game.holding.map(shortFund).join(", ")}</span></li>
              </ol>
            )}
            {starters.length > 0 && <p>{followers === 0
              ? `Nobody follows. A drop of ${usd(price * last.drop)} isn't enough to make the others leave.`
              : `${plural(starters.length, "fund")} started it and ${followers} followed.`}</p>}

            <h3 className="step">Could fear alone start a rush?</h3>
            <p>
              If everyone stays calm, nobody has a reason to sell.{" "}
              {game.worst === 0 ? "Fear wouldn't be enough here either: even a fund that expected all the others to sell would do better by staying."
                : <>But if every fund expected the others to sell, <b>{game.worst === game.owners.length ? `all ${game.worst}` : `${game.worst} of ${game.owners.length}`}</b> would
                  be right to sell, and the price would fall to about {usd(price * (1 - game.worst_drop))}. Same stock, same facts, two very different endings. That is why crowding matters.</>}
            </p>
            <button className="main" onClick={() => open({ stock: stock.cusip })}>See every owner and the filings</button>
          </>}
          </>}
        </article>
      </div>

      {board && (
        <section className="compare">
          <h2>Which of the {board.length} most crowded stocks are easiest to tip?</h2>
          <div className="scroll" tabIndex={0} role="region" aria-label="Comparison table, scrolls sideways">
            <table className="plain">
              <thead><tr><th scope="col">Company</th><th scope="col" className="number">Owners</th><th scope="col" className="number">Drop if all sell</th><th scope="col" className="number">Leaving becomes better at</th><th scope="col" className="number">Big owners needed to start a run</th></tr></thead>
              <tbody>{(all ? board : board.slice(0, 15)).map((g) => {
                const s = stocks.find((one) => one.cusip === g.cusip);
                return s && (
                  <tr key={g.cusip}><th scope="row"><button onClick={() => pick(g.cusip)}>{s.name}</button> <small>{s.ticker}</small></th>
                    <td className="number">{g.owners}</td><td className="number">{percent(g.full_drop)}</td>
                    <td className="number">{g.tip == null ? "never" : g.tip < 0.01 ? "under 1% sold" : `${percent(g.tip, 0)} sold`}</td>
                    <td className="number">{g.starters ?? "no run"}</td></tr>
                );
              })}</tbody>
            </table>
          </div>
          {!all && board.length > 15 && <p className="more"><button onClick={() => setAll(true)}>Show all {board.length}</button></p>}
          <p className="hint">This table uses percentages, because a $5 fall is small for a $500 stock and big for a $20 one. A run here means at least half of the other owners follow. The biggest owners sell first. If more than half would have to start it, it isn't a run.</p>
        </section>
      )}
      <div className="limits">
        <h2>What this can't tell you</h2>
        <ul>
          <li><b>It isn't a forecast.</b> It shows what could be fragile if these guesses were right.</li>
          <li><b>Big price drops are rough.</b> The formula, called the square-root law, was measured on orders much smaller than all these funds selling together.</li>
          <li><b>Funds with a bigger share of their money in the stock are assumed to expect more from it,</b> so they leave last. Real funds may not behave that way.</li>
          <li><b>Real funds can't see each other sell.</b> They can also sell in part, and other investors could step in and buy.</li>
        </ul>
      </div>
    </>
  );
}
