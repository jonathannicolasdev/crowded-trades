import { useEffect, useRef, useState } from "react";
import { day, days, signed } from "./format.js";

const REASONS = { "no source": "had no source", number: "contained a number", "not in source": "didn't match the source" };
const WAITING = ["What the funds themselves say", "What the company does", "What could attract an investor", "What could go wrong"];

function Part({ part }) {
  const removed = Object.entries(part.removed);
  const count = removed.reduce((n, [, k]) => n + k, 0);
  return (
    <section className="part">
      <h3>{part.title}</h3>
      {part.sentences.length > 0
        ? <p>{part.sentences.map((s, i) => <span key={i}>{s.text} {s.sources.map((n) => <a key={n} className="cite" href={`#source-${n}`} aria-label={`Source ${n}`}>{n}</a>)} </span>)}</p>
        : part.section === "funds" && !part.found
          ? <p><b>We don't know their real reasons.</b> No letter or Schedule 13D from these funds is in your library. Most funds never have to explain a purchase.</p>
          : <p>{part.found ? "The passages didn't give an answer that passed the checks." : "Your library has no company filing for this."}</p>}
      {count > 0 && <p className="hint">{count} AI sentence{count === 1 ? " was" : "s were"} removed: {removed.map(([why, n]) => `${n} ${REASONS[why]}`).join(", ")}.</p>}
    </section>
  );
}

function Command({ children }) {
  return <pre className="command"><code>{children}</code></pre>;
}

export default function Why({ stocks, quarter, picked, setPicked, open }) {
  const [library, setLibrary] = useState(null);
  const [answer, setAnswer] = useState({ cusip: null, parts: [], busy: false, problem: "" });
  const request = useRef(null);

  const look = () => fetch("/api/why").then((r) => (r.ok ? r.json() : Promise.reject())).then(setLibrary)
    .catch(() => setLibrary({ ready: {}, problem: "The page lost contact with the app. Check that python app.py is still running." }));
  useEffect(() => { look(); return () => request.current?.abort(); }, []);

  if (!library) return <p>Opening the library…</p>;
  const listed = stocks.filter((s) => library.ready[s.cusip]);
  const stock = stocks.find((s) => s.cusip === picked) ?? listed[0];
  const ready = stock && library.ready[stock.cusip];
  const mine = stock && answer.cusip === stock.cusip ? answer : { parts: [], busy: false, problem: "" };
  const done = mine.parts.length === WAITING.length;

  const pick = (cusip) => { request.current?.abort(); setPicked(cusip); };
  const explain = async () => {
    request.current?.abort();
    const stop = (request.current = new AbortController());
    const cusip = stock.cusip;
    const update = (change) => !stop.signal.aborted && setAnswer((a) => ({ ...a, ...change(a) }));
    setAnswer({ cusip, parts: [], busy: true, problem: "" });
    try {
      const response = await fetch(`/api/why/${cusip}`, { signal: stop.signal });
      if (!response.ok) throw new Error();
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let rest = "";
      for (;;) {
        const { value, done: end } = await reader.read();
        if (end) break;
        const lines = (rest + value).split("\n");
        rest = lines.pop();
        for (const line of lines) {
          const part = JSON.parse(line);
          update((a) => (part.problem ? { problem: part.problem } : { parts: [...a.parts, part] }));
        }
      }
      update(() => ({ busy: false }));
    } catch {
      update(() => ({ busy: false, problem: "The answer stopped early. Check that python app.py is still running, then try again." }));
    }
  };

  const sources = mine.parts.flatMap((p) => p.sources).sort((a, b) => a.number - b.number);
  return (
    <>
      <p className="how">
        A 13F filing says <b>what</b> a fund owns, never <b>why</b>. This page looks for reasons in documents: what the funds wrote, and what the company
        says about itself. An AI on your own computer writes the summary, and every sentence links to its source.
      </p>
      {library.problem && <p className="problem" role="alert">{library.problem} <button className="link" onClick={look}>Try again</button></p>}
      <div className="summary why">
        <section className="ranking">
          <h2>In your library</h2>
          {listed.length === 0 && !library.problem && <p className="hint">{Object.keys(library.ready).length ? "No match." : "Nothing yet."}</p>}
          <ol className="short">
            {(!stock || listed.includes(stock) ? listed : [stock, ...listed]).map((s) => (
              <li key={s.cusip}><button aria-pressed={s === stock} onClick={() => pick(s.cusip)}><span className="place">{s.place}</span><span className="who"><b>{s.name}</b></span></button></li>
            ))}
          </ol>
          <p className="hint">To add stocks, run one of these in Terminal:</p>
          <Command>{"python library.py SE MA\npython library.py --top 12"}</Command>
          <p className="hint">The number is the crowding rank.</p>
        </section>

        <article className="story">
          {!stock && <><h2>Your library is empty</h2><p>Get the documents for the most crowded stocks first. In Terminal, run:</p><Command>python library.py --top 12</Command></>}
          {stock && <>
            <p className="sub">{stock.ticker} · {stock.name}</p>
            <h2>Why might {stock.funds} funds own it?</h2>
            <p className="facts">
              <span><b>{stock.funds}</b> funds own it</span><span><b>{signed(stock.funds_change)}</b> since last quarter</span>
              <span><b>{days(stock.days_to_sell)}</b> days for all to sell</span><span><b>{Math.round(stock.score * 100)}</b> crowding score</span>
            </p>
            <p className="hint">These numbers come from the filings and trading volume, not from AI. Held on {day(quarter)}, latest filing {day(stock.last_filed)}.</p>

            {!ready && !library.problem && <><p>This stock isn't in your library yet. In Terminal, run this, then try again:</p><Command>{`python library.py ${stock.ticker}`}</Command><button className="main" onClick={look}>Try again</button></>}
            {ready && !mine.busy && !done && <p><button className="main" onClick={explain}>{mine.problem ? "Try again" : "Explain with AI"}</button></p>}
            {mine.problem && <p className="problem" role="alert">{mine.problem}</p>}
            {(mine.busy || mine.parts.length > 0) && <p className="ai">Written by AI from the sources below. It can be wrong, so check them.</p>}
            <div aria-live="polite">
              {mine.parts.map((p) => <Part key={p.section} part={p} />)}
              {mine.busy && !done && <section className="part waiting"><h3>{WAITING[mine.parts.length]}</h3><p>Reading the sources. The first answer can take a minute.</p></section>}
            </div>
            {sources.length > 0 && <>
              <h3 className="step">Sources</h3>
              <ol className="sources">
                {sources.map((s) => (
                  <li key={s.number} id={`source-${s.number}`} tabIndex={-1}>
                    <b>{s.number}</b>
                    <div>
                      <p>{s.fund && <strong>{s.fund}, </strong>}{s.form}, {s.kind === "letter" ? "dated" : "filed"} {day(s.filed)}{" "}
                        {s.url && <a href={s.url} target="_blank" rel="noreferrer">Open on sec.gov</a>}</p>
                      <details><summary>Read the passage</summary><blockquote>{s.text}</blockquote></details>
                    </div>
                  </li>
                ))}
              </ol>
            </>}
            <p><button className="link" onClick={() => open({ stock: stock.cusip })}>See every owner and the filings</button></p>
          </>}
        </article>
      </div>
      <div className="limits">
        <h2>How to read this</h2>
        <ul>
          <li><b>Only the first part is about the funds' reasons.</b> The rest is the company describing itself, which explains what there is to like, not why anyone bought it.</li>
          <li><b>Companies present themselves well.</b> "What could attract an investor" is their own view.</li>
          <li><b>The AI may not write numbers.</b> A sentence is removed if it has a number, has no source, or shares too few words with its source. Those checks catch many mistakes, not all.</li>
          <li><b>Short positions are missing.</b> A fund may own a stock only to balance a bet against another one.</li>
        </ul>
      </div>
    </>
  );
}
