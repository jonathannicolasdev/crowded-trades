import { useEffect, useMemo, useState } from "react";
import { days, percent, shortFund } from "./format.js";

const DEFAULTS = { gain: 3, cost: 0.5, strength: 1, spread: 50 };
const SLIDERS = [
  ["gain", "Gain a fund expects by holding", 0, 15, 0.5, (v) => `${v}%`],
  ["cost", "Cost of selling now", 0, 5, 0.25, (v) => `${v}%`],
  ["strength", "How hard selling pushes the price", 0.5, 4, 0.25, (v) => (v === 1 ? "normal" : `${v}× normal`)],
  ["spread", "How much funds disagree on the gain", 0, 100, 10, (v) => (v === 0 ? "not at all" : `±${v}%`)],
];
const LISTED = 12;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function useJson(url) {
  const [state, setState] = useState({ data: null, failed: false });
  useEffect(() => {
    if (!url) return;
    const stop = new AbortController();
    const wait = setTimeout(() => {
      fetch(url, { signal: stop.signal })
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then((data) => setState({ data, failed: false }))
        .catch((e) => e?.name !== "AbortError" && setState({ data: null, failed: true }));
    }, 80); // a short pause, so dragging a slider doesn't ask for every value on the way
    return () => { clearTimeout(wait); stop.abort(); };
  }, [url]);
  return state;
}

const W = 640, H = 270, L = 50, R = 96, T = 14, B = 44;

function Chart({ game }) {
  const [at, setAt] = useState(null);
  const values = game.curve.flatMap((p) => [p.hold, p.sell, 0]);
  const top = Math.max(...values), low = Math.min(...values), room = (top - low) * 0.1 || 0.01;
  const x = (v) => L + v * (W - L - R);
  const y = (v) => T + ((top + room - v) / (top - low + 2 * room)) * (H - T - B);
  const path = (key) => game.curve.map((p, i) => `${i ? "L" : "M"}${x(p.sold).toFixed(1)},${y(p[key]).toFixed(1)}`).join("");
  const gap = [0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5].find((g) => (top - low) / g <= 5) ?? 1;
  const ticks = []; for (let v = Math.ceil(low / gap); v * gap <= top; v++) ticks.push(v * gap);
  const end = game.curve.at(-1);
  const apart = Math.abs(y(end.hold) - y(end.sell)) < 20 ? (y(end.hold) > y(end.sell) ? 12 : -12) : 0;
  const point = at == null ? null : game.curve[at];
  const move = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    const v = (((e.clientX - box.left) / box.width) * W - L) / (W - L - R);
    setAt(v < -0.02 || v > 1.02 ? null : Math.round(Math.min(1, Math.max(0, v)) * (game.curve.length - 1)));
  };
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" onMouseMove={move} onMouseLeave={() => setAt(null)}
        aria-label={game.tip == null ? "Holding stays better than selling, however many shares are sold" : `Holding becomes worse than selling once ${percent(game.tip, 0)} of the shares are sold`}>
        {game.tip != null && <rect className="danger" x={x(game.tip)} y={T} width={x(1) - x(game.tip)} height={H - T - B} />}
        {ticks.map((v) => <g key={v}><line className={Math.abs(v) < 1e-9 ? "zero" : "grid"} x1={L} x2={x(1)} y1={y(v)} y2={y(v)} /><text x={L - 8} y={y(v) + 4} textAnchor="end">{percent(v, gap < 0.01 ? 1 : 0)}</text></g>)}
        {[0, 0.25, 0.5, 0.75, 1].map((v) => <text key={v} x={x(v)} y={H - B + 18} textAnchor="middle">{percent(v, 0)}</text>)}
        <text x={x(0.5)} y={H - 6} textAnchor="middle">Share of these funds' stock already sold</text>
        <path className="sell" d={path("sell")} /><path className="hold" d={path("hold")} />
        <text className="name" x={x(1) + 9} y={y(end.hold) + 4 + apart}>Hold</text><text className="name" x={x(1) + 9} y={y(end.sell) + 4 - apart}>Sell now</text>
        {game.tip != null && <circle cx={x(game.tip)} cy={y(-game.cost)} r="6" />}
        {point && <line className="cursor" x1={x(point.sold)} x2={x(point.sold)} y1={T} y2={H - B} />}
      </svg>
      <figcaption>
        {point ? <><b>{percent(point.sold, 0)} sold:</b> holding returns {percent(point.hold)}, selling now returns {percent(point.sell)}.</>
          : "What an average fund ends up with. Move over the chart for the numbers."}
      </figcaption>
    </figure>
  );
}

export default function Game({ stocks, focused, open }) {
  const [rules, setRules] = useState(DEFAULTS);
  const [picked, setPicked] = useState(null);
  const [start, setStart] = useState(null); // null = the biggest owner
  const [all, setAll] = useState(false);
  const listed = stocks.slice(0, LISTED);
  const stock = stocks.find((s) => s.cusip === picked) ?? listed[0];
  const query = useMemo(() => new URLSearchParams({ ...rules, focused }).toString(), [rules, focused]);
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

  return (
    <>
      <p className="how">
        Each fund chooses: <b>hold</b> and hope for a gain, or <b>sell now</b> and pay a small cost. Holding is fine until enough others sell and push
        the price down. Change the assumptions and see when it stops being the best choice.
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
            {SLIDERS.map(([key, label, min, max, step, show]) => (
              <label key={key}><span>{label}<b>{show(rules[key])}</b></span>
                <input type="range" min={min} max={max} step={step} value={rules[key]} onChange={(e) => setRules({ ...rules, [key]: Number(e.target.value) })} /></label>
            ))}
            <button className="link" onClick={() => setRules(DEFAULTS)}>Back to the starting values</button>
            <p className="hint">These are guesses, not facts. No filing says what a fund expects.</p>
          </div>
        </section>

        <article className="story" aria-live="polite">
          <p className="sub">{stock.ticker} · {stock.name}</p>
          {failed && <p role="alert">There isn't enough price data to play this one. Pick another stock.</p>}
          {!ready && !failed && <p>Working it out…</p>}
          {ready && !failed && <>
            {game.tip == null
              ? <h2>For an average fund, <em>holding stays best</em>, even if all the others sell</h2>
              : <h2>Holding stops being best once <em className="exit">{game.tip < 0.01 ? "under 1%" : percent(game.tip, 0)}</em> of these funds' stock is sold</h2>}
            <p>
              If all {game.owners.length} owners sold, the price would fall about <b>{percent(game.full_drop)}</b>. It normally moves about {percent(game.move)} in
              a day, and together they hold {days(game.total / game.adv)} days' worth of all trading.
            </p>
            <Chart game={game} />

            <h3 className="step">3. Who sells first? <small>Click to change</small></h3>
            <div className="chips">
              {game.owners.map((o) => (
                <button key={o.fund} aria-pressed={starters.includes(o.fund)} onClick={() => toggle(o.fund)}>{shortFund(o.fund)} <small>{percent(o.share, 0)}</small></button>
              ))}
            </div>
            <p className="hint">The number is how much of the group's stock that fund holds.</p>

            <h3 className="step">What happens next</h3>
            {!starters.length ? <p>Nobody sells, so the price doesn't fall and nobody has a reason to leave.</p> : (
              <ol className="chain">
                {game.rounds.map((r, i) => (
                  <li key={i}><b>{i ? `Then ${r.funds.length} follow${r.funds.length === 1 ? "s" : ""}` : `${plural(r.funds.length, "fund")} sell${r.funds.length === 1 ? "s" : ""}`}</b>
                    <span>{r.funds.map(shortFund).join(", ")}</span><em>price down {percent(r.drop)}</em></li>
                ))}
                <li className="end"><b>{game.holding.length ? `${game.holding.length} still hold${game.holding.length === 1 ? "s" : ""}` : "Nobody is left"}</b><span>{game.holding.map(shortFund).join(", ")}</span></li>
              </ol>
            )}
            {starters.length > 0 && <p>{followers === 0
              ? `Nobody follows. A ${percent(last.drop)} drop isn't enough to make the others leave.`
              : `${plural(starters.length, "fund")} started it and ${followers} followed.`}</p>}

            <h3 className="step">Could it turn into a run?</h3>
            <p>
              Staying calm always works: if nobody sells, nobody needs to.{" "}
              {game.worst === 0 ? "And a run can't hold together here. Even if funds expected the others to sell, they'd do better by holding."
                : <>But fear can work too. If every fund expected the others to sell, <b>{game.worst === game.owners.length ? `all ${game.worst}` : `${game.worst} of ${game.owners.length}`}</b> would
                  be right to sell, and the price would fall about {percent(game.worst_drop)}. Same stock, same facts, two very different endings.</>}
            </p>
            <button className="main" onClick={() => open({ stock: stock.cusip })}>See every owner and the filings</button>
          </>}
        </article>
      </div>

      {board && (
        <section className="compare">
          <h2>Which of the {board.length} most crowded stocks tip most easily?</h2>
          <div className="scroll" tabIndex={0} role="region" aria-label="Comparison table, scrolls sideways">
            <table className="plain">
              <thead><tr><th scope="col">Company</th><th scope="col" className="number">Owners</th><th scope="col" className="number">Drop if all sell</th><th scope="col" className="number">Holding stops being best at</th><th scope="col" className="number">Big owners needed to start a run</th></tr></thead>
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
          <p className="hint">A run here means at least half of the other owners follow. The biggest owners sell first. If more than half would have to start it, it isn't a run.</p>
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
