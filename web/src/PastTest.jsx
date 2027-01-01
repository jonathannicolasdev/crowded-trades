import { useState } from "react";
import { day, niceName, percent, whole } from "./format.js";
import { useJson } from "./useJson.js";
import { Search } from "./Look.jsx";

const signed = (v, digits = 1) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${percent(Math.abs(v), digits)}`);
const ANSWERS = {
  yes: ["Yes", "Crowded stocks fell more than similar stocks."],
  unclear: ["No clear difference", "Crowded stocks did not clearly fall more than similar stocks."],
  opposite: ["No, the opposite", "Crowded stocks fell less than similar stocks."],
  mixed: ["Mixed", "Bad days and bigger drops point in different directions."],
  "not enough": ["Can't say yet", "There were too few bad days to tell."],
};
const VERSIONS = {
  main: "Top 10% by crowding score (the real test)", "top 5%": "Top 5% instead", "top 20%": "Top 20% instead",
  "without broad funds": "Without funds that own a bit of everything", "most owners only": "Ranked only by number of owners", "longest to sell only": "Ranked only by days to sell",
};

// Where the true value probably is, next to zero.
function Range({ bad, scale }) {
  const at = (v) => `${50 + (v / scale) * 50}%`;
  return (
    <div className="range" role="img" aria-label={`Probably between ${signed(bad.low, 2)} and ${signed(bad.high, 2)}`}>
      <i className="zero" /><i className="span" style={{ left: at(bad.low), right: `${50 - (bad.high / scale) * 50}%` }} /><i className="dot" style={{ left: at(bad.gap) }} />
    </div>
  );
}

function Drop({ drop, largest }) {
  const bar = (label, value, kind) => (
    <div><span>{label}</span><i className={kind} style={{ width: `${(Math.max(0, -value) / largest) * 100}%` }} /><b>{signed(value)}</b></div>
  );
  const usual = drop.usual && drop.gap >= drop.usual[0] && drop.gap <= drop.usual[1];
  return (
    <li>
      <h4>{day(drop.start)} to {day(drop.end)}</h4>
      <div className="fell">{bar("The market", drop.market, "market")}{bar("Similar stocks", drop.similar, "similar")}{bar("Crowded stocks", drop.crowded, "crowded")}</div>
      <p>Crowded stocks did <b>{percent(Math.abs(drop.gap))} {drop.gap < 0 ? "worse" : "better"}</b> than similar ones. {drop.worse} of {drop.pairs} did worse than their match.
        {drop.usual && (usual ? " A gap this size is normal, even without a drop." : " That is more than the usual ups and downs.")}</p>
      <details className="fold"><summary>See some of the stocks</summary>
        <table><thead><tr><th>Crowded stock</th><th className="n">Owners</th><th className="n">It did</th><th className="n">Similar stocks did</th></tr></thead>
          <tbody>{drop.examples.map((e) => <tr key={e.ticker}><td>{niceName(e.name, e.ticker)} <small>{e.ticker}</small></td><td className="n">{e.funds}</td><td className="n">{signed(e.crowded)}</td><td className="n">{signed(e.similar)}</td></tr>)}</tbody></table>
        <p className="hint">The most crowded ones, as ranked on {day(drop.ranking)}.{drop.usual && ` Outside of drops, the gap over ${drop.days} trading days was usually between ${signed(drop.usual[0])} and ${signed(drop.usual[1])}.`}</p>
      </details>
    </li>
  );
}

function OneStock({ ticker, drops, close }) {
  const { data, failed } = useJson(`/api/backtest/${encodeURIComponent(ticker)}`);
  if (failed) return <p className="problem" role="alert">That didn't load. Check that python app.py is still running.</p>;
  if (!data) return <p>Looking it up…</p>;
  if (!data.stock) return <p className="problem" role="alert">{data.problem}</p>;
  const s = data.stock, name = niceName(s.name, s.ticker), bad = s.bad;
  const largest = Math.max(...s.drops.flatMap((d) => [-d.market, -d.stock, -(d.similar ?? 0)]), 0.01);
  const fair = s.drops.filter((d) => d.similar != null);
  const worse = fair.filter((d) => d.stock < d.similar).length, crowded = s.drops.filter((d) => d.crowded).length;
  const bar = (label, v, kind) => <div><span>{label}</span><i className={kind} style={{ width: `${(Math.max(0, -v) / largest) * 100}%` }} /><b>{signed(v)}</b></div>;
  return (
    <article className="story past one">
      <p className="sub">{s.ticker} · in the market drops since {day(drops[0]?.start ?? s.drops[0]?.start)}</p>
      <h2>{name} was crowded in <em>{crowded} of {s.drops.length}</em> drops</h2>
      <p className="answer">{fair.length ? <>It fell more than similar stocks in <b>{worse} of {fair.length}</b>.</> : "No stock was similar enough to compare it with, so only the market is shown."}
        {bad.count > 1 && <> On the {bad.count} bad days, it moved <b>{signed(bad.stock)}</b> on average while the market moved {signed(bad.market)}.</>}</p>
      <ol className="drops">{s.drops.map((d) => (
        <li key={d.start}>
          <h4>{day(d.start)} to {day(d.end)} <span className={d.crowded ? "tag on" : "tag"}>{d.crowded ? "crowded then" : "not crowded then"}</span></h4>
          <div className="fell">{bar("The market", d.market, "market")}{d.similar != null && bar("Similar stocks", d.similar, "similar")}{bar(name, d.stock, "crowded")}</div>
          <p>{d.funds} of your funds owned it{d.place ? `, and it ranked ${whole(d.place)} of ${whole(d.of)}` : ", too few to rank it"}.{" "}
            {d.similar != null ? <>It did <b>{percent(Math.abs(d.stock - d.similar))} {d.stock < d.similar ? "worse" : "better"}</b> than similar stocks ({d.twins.join(", ")}).</>
              : <>It usually moved {d.beta.toFixed(1)}% for each 1% of the market, so about {signed(d.beta * d.market)} would have been normal for it.</>}</p>
        </li>
      ))}</ol>
      <p className="caution"><b>One stock is a story, not a test.</b> A single company falls for its own reasons, like bad results, so this can't show that crowding caused anything. Only the comparison of hundreds of stocks below can hint at that.</p>
      <p className="hint">Ranked with what was public when each drop began. "Crowded" means the top 10%.</p>
      <p><button className="link" onClick={close}>Close</button></p>
    </article>
  );
}

export default function PastTest() {
  const [all, setAll] = useState(false);
  const [one, setOne] = useState(null);
  const { data, failed } = useJson("/api/backtest");
  if (failed) return <p className="problem" role="alert">The result didn't load. Check that python app.py is still running.</p>;
  if (!data) return <p>Loading the result…</p>;
  if (!data.result) return (
    <article className="story past">
      <h2>Did crowded stocks really fall more?</h2>
      <p>This tests the idea behind the whole project on two years of real prices. It hasn't been run yet.</p>
      {data.missing.map((m) => <p key={m}>{m}</p>)}
      {!data.missing.length && <p>Everything it needs is here. In Terminal, run <code>python backtest.py</code>, then refresh this page.</p>}
    </article>
  );
  const r = data.result, bad = r.bad, [short, long] = ANSWERS[r.verdict];
  const largest = Math.max(...r.drops.flatMap((d) => [-d.market, -d.similar, -d.crowded]), 0.01);
  const scale = Math.max(...r.versions.flatMap((v) => [Math.abs(v.bad.low ?? 0), Math.abs(v.bad.high ?? 0)]), 0.001) * 1.1;
  const worse = r.drops.filter((d) => d.gap < 0).length;
  const row = (label, field, show) => r.similar[field] && <tr><th scope="row">{label}</th><td className="n">{show(r.similar[field].crowded)}</td><td className="n">{show(r.similar[field].similar)}</td></tr>;
  return (
    <>
      <Search pick={setOne} label="Check one stock in past drops" focus={false} />
      {one && <OneStock key={one} ticker={one} drops={r.drops} close={() => setOne(null)} />}
      <article className="story past">
        <p className="sub">All stocks together: when the market dropped, did crowded stocks fall more than similar ones?</p>
        <h2><em>{short}.</em></h2>
        <p className="answer">{long} Tested on real prices from {day(r.first)} to {day(r.last)}.</p>

        {bad.low != null && <section>
          <h3 className="step">On bad days</h3>
          <p>The market fell {percent(r.bad_day)} or more on <b>{bad.count} days</b>. On those days, crowded stocks did <b>{signed(bad.gap, 2)}</b> compared with similar ones. On all other days it was {signed(r.other.gap, 2)}.</p>
          <Range bad={bad} scale={scale} />
          <p className="range-key"><span>← crowded did worse</span><span>no difference</span><span>crowded did better →</span></p>
          <p className="hint">The dot is what we measured. The bar shows where the true value probably is, from {signed(bad.low, 2)} to {signed(bad.high, 2)}. {bad.low <= 0 && bad.high >= 0 ? "It includes zero, so this could be chance." : "It doesn't include zero, so chance alone is an unlikely explanation."}</p>
        </section>}

        <section>
          <h3 className="step">In each bigger drop</h3>
          {r.drops.length ? <>
            <p>The market fell {percent(r.drop, 0)} or more from a high {r.drops.length === 1 ? "once" : `${r.drops.length} times`}. Crowded stocks did worse in {worse} of {r.drops.length}.</p>
            <ol className="drops">{r.drops.map((d) => <Drop key={d.start} drop={d} largest={largest} />)}</ol>
          </> : <p>The market never fell {percent(r.drop, 0)} or more from a high in this time.</p>}
        </section>

        <section>
          <h3 className="step">Would another choice have changed the answer?</h3>
          <p>The first line is the real test, chosen before seeing any result. The others show whether the answer depends on that choice.</p>
          <div className="wide"><table className="versions"><thead><tr><th>What counts as crowded</th><th>Gap on bad days</th><th className="n">Worse in</th><th>Answer</th></tr></thead>
            <tbody>{r.versions.map((v) => <tr key={v.name}><td>{VERSIONS[v.name] ?? v.name}</td><td>{v.bad.low != null && <Range bad={v.bad} scale={scale} />}<small>{signed(v.bad.gap, 2)}</small></td><td className="n">{v.worse} of {v.drops} drops</td><td>{ANSWERS[v.verdict][0]}</td></tr>)}</tbody></table></div>
        </section>
      </article>

      <div className="limits">
        <h2>How it was done</h2>
        <ol>
          <li><b>Only what was public.</b> Each ranking waited until the funds had filed, and used nothing that came later.</li>
          <li><b>Pick the crowded stocks.</b> The top 10% of the ranking, each quarter.</li>
          <li><b>Find a fair comparison.</b> Each one is matched with up to 3 stocks that aren't crowded but moved with the same industry, and had a similar size, sensitivity to the market, daily wobble and recent run.</li>
          <li><b>Wait for the market to fall,</b> and compare the two groups.</li>
        </ol>
        <details className="fold"><summary>Were the matches really similar?</summary>
          <table><thead><tr><th>A typical stock</th><th className="n">Crowded</th><th className="n">Similar</th></tr></thead><tbody>
            {row("Owned by, of your funds", "funds", (v) => v.toFixed(0))}
            {row("Traded per day", "traded", (v) => `$${whole(Math.round(v / 1e6))}m`)}
            {row("Moves when the market moves 1%", "beta", (v) => `${v.toFixed(2)}%`)}
            {row("Normal daily wobble", "wobble", (v) => percent(v))}
            {row("Change in the 3 months before", "run", (v) => signed(v))}
          </tbody></table>
          <p>The first line should differ a lot. The others should be close. A small leftover difference in market sensitivity is taken out.</p>
        </details>
        <details className="fold" open={all} onToggle={(e) => setAll(e.currentTarget.open)}><summary>The {r.rankings.length} rankings</summary>
          <table><thead><tr><th>Holdings on</th><th>Ranked on</th><th className="n">Crowded</th><th className="n">With a match</th></tr></thead>
            <tbody>{r.rankings.map((x) => <tr key={x.day}><td>{day(x.quarter)}</td><td>{day(x.day)}</td><td className="n">{x.crowded}</td><td className="n">{x.paired}</td></tr>)}</tbody></table>
        </details>
      </div>
      <div className="limits">
        <h2>What this can't tell you</h2>
        <ul>
          <li><b>Two years is short.</b> There were only a few big drops. This is a clue, not proof, and the next drop can be different.</li>
          <li><b>The funds were picked today.</b> They did well enough to still be here, which can make their stocks look better than they were.</li>
          <li><b>Short positions are missing,</b> and filings are up to 4.5 months old by the time the next ones arrive. A fund may have sold long before a drop.</li>
          <li><b>Some things are guesses.</b> "Industry" comes from how a stock moved, and dividends aren't counted.</li>
        </ul>
      </div>
    </>
  );
}
