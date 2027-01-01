import { useEffect, useRef, useState } from "react";
import { day, days, niceName, percent, shortFund, whole } from "./format.js";

const REASONS = { "no source": "had no source", number: "contained a number", "not in source": "didn't match the source" };
const LOST = "The page lost contact with the app. Check that python app.py is still running, then try again.";
const SHOWN = 6;
const ask = (url, options) => fetch(url, options).then((r) => (r.ok ? r.json() : Promise.reject(r)));
const post = (url, body) => ask(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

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

// Read by code from the figures the company sent to the SEC. The AI never touches these.
function Figures({ figures }) {
  const { years, quarter, words } = figures;
  const largest = Math.max(...years.map((y) => y.sales)), last = years.at(-1);
  return (
    <section className="figures">
      <h3 className="step">The business in numbers</h3>
      <p>{words.join(" ")}</p>
      <table>
        <thead><tr><th scope="col">Year to</th><th scope="col">Sales</th><th scope="col">Profit</th></tr></thead>
        <tbody>{years.map((y) => (
          <tr key={y.end}><th scope="row">{day(y.end)}</th>
            <td><i style={{ width: `${Math.max(0, y.sales / largest) * 100}%` }} /><span>{y.sales_text}</span></td>
            <td>{y.profit_text ?? "–"}</td></tr>
        ))}</tbody>
      </table>
      <p className="hint">Reported by the company, not written by AI. Year: <a href={last.url} target="_blank" rel="noreferrer">{last.form} filed {day(last.filed)}</a>.
        {quarter && <> Newest quarter: <a href={quarter.url} target="_blank" rel="noreferrer">{quarter.form} filed {day(quarter.filed)}</a>.</>}</p>
    </section>
  );
}

function EmailForm({ done, children }) {
  const [email, setEmail] = useState("");
  const [state, setState] = useState({ busy: false, problem: "" });
  const save = (e) => {
    e.preventDefault();
    setState({ busy: true, problem: "" });
    post("/api/email", { email: email.trim() })
      .then(({ problem }) => { setState({ busy: false, problem: problem ?? "" }); if (!problem) done(); })
      .catch((r) => setState({ busy: false, problem: r?.status === 422 ? "That doesn't look like an email address." : LOST }));
  };
  return (
    <form className="email" onSubmit={save}>
      <p>{children} The SEC asks who is calling, so it needs your email. Only the SEC gets it, and the app forgets it when you stop it.</p>
      <label>Your email <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" autoComplete="email" /></label>
      <button className="main" disabled={state.busy}>{state.busy ? "Checking…" : "Continue"}</button>
      {state.problem && <p className="problem" role="alert">{state.problem}</p>}
    </form>
  );
}

export function Search({ pick, label = "Which stock do you have in mind?", focus = true }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState(null);
  const [again, setAgain] = useState(0);
  const query = text.trim();
  useEffect(() => {
    if (!query) { setResult(null); return; }
    const stop = new AbortController();
    const wait = setTimeout(() => ask(`/api/search?q=${encodeURIComponent(query)}`, { signal: stop.signal })
      .then((r) => setResult({ ...r, query })).catch((e) => e?.name !== "AbortError" && setResult({ found: [], everywhere: true, query, failed: true })), 120);
    return () => { clearTimeout(wait); stop.abort(); };
  }, [query, again]);
  const choose = (company) => { setText(""); pick(company.ticker); };
  const fresh = result?.query === query;
  return (
    <div className="finder">
      <form role="search" onSubmit={(e) => { e.preventDefault(); if (fresh && result.found[0]) choose(result.found[0]); }}>
        <label htmlFor="finder">{label}</label>
        <input id="finder" type="search" autoFocus={focus} autoComplete="off" maxLength={60} value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a company or ticker, like NVDA" />
      </form>
      {query && result && <div className="results" aria-live="polite">
        <ul>{result.found.map((c) => (
          <li key={c.ticker}><button onClick={() => choose(c)}><b>{c.ticker}</b><span>{niceName(c.name, c.ticker)}</span>
            <small>{c.funds ? `${c.funds} fund${c.funds === 1 ? "" : "s"} own it` : "no funds own it"}</small></button></li>
        ))}</ul>
        {fresh && !result.found.length && result.everywhere && <p className="hint">{result.failed ? LOST : "No match. Only companies listed in the US are here."}</p>}
        {fresh && !result.found.length && !result.everywhere && <EmailForm done={() => setAgain((n) => n + 1)}>None of your funds own a match. To search every company listed in the US, the app needs the SEC's list.</EmailForm>}
      </div>}
    </div>
  );
}

// The same numbers as sentences, compared with every other ranked stock.
function PlainWords({ stock, board, pace, play }) {
  const beats = (field) => board.stocks.filter((s) => s[field] < stock[field]).length / board.stocks.length;
  const owners = beats("funds"), exit = beats("days_to_sell");
  const many = owners >= 0.75, slow = exit >= 0.75;
  const toSell = (stock.days_to_sell * board.pace * 100) / pace;
  const change = stock.funds_change;
  return (
    <section className="plainly">
      <h3>{many && slow ? "Many owners and a slow way out. This is what crowded means."
        : many ? "Popular, but not unusually hard to leave."
          : slow ? "Not many owners, but they would need a long time to sell."
            : "Not crowded compared with the others."}</h3>
      <dl>
        <div><dt>How popular is it?</dt><dd><b>{stock.funds} of {board.funds.length} funds</b> own it, more than {percent(owners, 0)} of the ranked stocks.</dd></div>
        <div><dt>How big is it for them?</dt><dd>On average it is <b>{percent(stock.avg_weight)}</b> of an owner's whole stock portfolio. The bigger this is, the more a fall would hurt.</dd></div>
        <div><dt>How hard is it to leave?</dt><dd>They would all need <b>{toSell < 1 ? "less than a trading day" : `about ${days(toSell)} trading days`}</b> to sell, longer than {percent(exit, 0)} of the ranked stocks.</dd></div>
        <div><dt>Is it filling up?</dt><dd>{change == null ? "There is no earlier quarter to compare with." : change > 0 ? <><b>Yes, {change} more</b> funds than last quarter.</> : change < 0 ? <><b>No, {-change} fewer</b> funds than last quarter.</> : <>The number of funds is <b>the same</b> as last quarter.</>}</dd></div>
      </dl>
      <p><button className="main" onClick={() => play(stock.cusip)}>What if they all sold?</button></p>
      <details className="fold"><summary>How is this worked out?</summary>
        <p>Days to sell is their {whole(stock.shares)} shares divided by {pace}% of the {whole(Math.round(stock.adv))} that trade on a normal day. The {pace}% is an assumption.</p>
        <p>The headline calls a number high when it beats at least 75% of the {whole(board.stocks.length)} ranked stocks. That line is our choice too. The crowding score, <b>{Math.round(stock.score * 100)} out of 100</b>, averages all four questions.</p>
      </details>
    </section>
  );
}

function Company({ ticker, board, pace, open, changed, play }) {
  const [company, setCompany] = useState(null);
  const [failed, setFailed] = useState("");
  const [parts, setParts] = useState([]);
  const [step, setStep] = useState("idle"); // idle, documents, email, reading, done
  const [problem, setProblem] = useState("");
  const stop = useRef(null), answer = useRef(null);

  const load = () => ask(`/api/company/${encodeURIComponent(ticker)}`).then((c) => { setCompany(c); return c; });
  useEffect(() => {
    load().catch((r) => setFailed(r?.status === 404 ? "No company with that ticker was found." : LOST));
    return () => stop.current?.abort();
  }, []);

  const explain = async (refresh) => {
    stop.current?.abort();
    const { signal } = (stop.current = new AbortController());
    const end = (next, message = "") => { if (!signal.aborted) { setStep(next); setProblem(message); } };
    setParts([]); setProblem("");
    try {
      if (refresh || !company.documents.length) {
        setStep("documents");
        const answer = await post(`/api/company/${encodeURIComponent(ticker)}/documents`);
        if (signal.aborted) return;
        if (answer.problem === "needs email") return end("email");
        if (answer.problem) return end("idle", answer.problem);
        await load(); changed();
      }
      if (signal.aborted) return;
      setStep("reading");
      const response = await fetch(`/api/why/${encodeURIComponent(ticker)}`, { signal });
      if (!response.ok) throw new Error();
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      for (let rest = ""; ;) {
        const { value, done } = await reader.read();
        if (done) break;
        const lines = (rest + value).split("\n");
        rest = lines.pop();
        for (const line of lines) {
          const part = JSON.parse(line);
          if (part.problem) return end("idle", part.problem);
          if (!signal.aborted) setParts((all) => [...all, part]);
        }
      }
      end("done");
    } catch { end("idle", LOST); }
  };

  if (failed) return <p className="problem" role="alert">{failed}</p>;
  if (!company) return <p>Looking it up…</p>;
  const stock = board.stocks.find((s) => s.cusip === company.id);
  const name = niceName(company.name, company.ticker);
  const owners = company.owners, largest = owners[0]?.weight || 1, one = owners.length === 1;
  const filed = owners.map((o) => o.filed).sort().at(-1);
  const sources = parts.flatMap((p) => p.sources).sort((a, b) => a.number - b.number);
  const busy = step === "documents" || step === "reading";
  return (
    <article className="story look">
      <p className="sub">{company.ticker}{stock ? ` · crowding rank ${whole(stock.place)} of ${whole(board.stocks.length)}` : ""}</p>
      <h2>{owners.length ? <><em>{owners.length} of {board.funds.length}</em> funds own {name}</> : <>None of the {board.funds.length} funds own {name}</>}</h2>
      <p><button className="main" onClick={() => { if (step === "idle") explain(false); answer.current.scrollIntoView({ block: "start" }); }}>
        {step === "idle" ? "Explain this company with AI" : busy ? "The AI is working. See it" : step === "email" ? "Enter your email to continue" : "Read the AI explanation"}</button></p>
      {stock ? <PlainWords stock={stock} board={board} pace={pace} play={play} /> : owners.length > 0 && <p>It has no crowding rank. That takes {board.min_funds} or more funds, a company stock rather than an ETF, and known trading volume.</p>}
      {owners.length > 0 && <>
        <h3 className="step">Who owns it</h3>
        <ul className="bars">{owners.slice(0, SHOWN).map((o) => (
          <li key={o.fund}><span>{shortFund(o.fund)}</span><i style={{ width: `${((o.weight ?? 0) / largest) * 100}%` }} /><b>{percent(o.weight, o.weight < 0.001 ? 2 : 1)}</b></li>
        ))}</ul>
        <p className="hint">Share of everything that fund reported in shares{owners.length > SHOWN ? `. ${owners.length - SHOWN} more own it` : ""}. Held on {day(board.quarter)}, latest filing {day(filed)}.</p>
        {stock && <p><button className="link" onClick={() => open({ stock: stock.cusip })}>See every owner and the filings</button></p>}
      </>}

      {company.figures && <Figures figures={company.figures} />}

      <h3 className="step" ref={answer}>{owners.length ? `Why might ${one ? "it" : "they"} own it?` : "What is this company about?"}</h3>
      {company.problem && <p className="problem" role="alert">{company.problem}</p>}
      {step === "idle" && <>
        <p><button className="main" onClick={() => explain(false)}>{problem || company.problem ? "Try again" : "Explain with AI"}</button></p>
        {!problem && !company.problem && !company.documents.length && <p className="hint">This first gets the company's newest reports from the SEC, which takes about half a minute.</p>}
      </>}
      {step === "email" && <EmailForm done={() => explain(true)}>The app needs to get this company's reports.</EmailForm>}
      {problem && <p className="problem" role="alert">{problem}</p>}
      {parts.length > 0 && <p className="ai">Written by AI{company.model && ` (${company.model})`} from the sources below. It can be wrong, so check them.</p>}
      <div aria-live="polite">
        {step === "documents" && <p className="wait">Getting the newest reports from the SEC and reading them in…</p>}
        {parts.map((p) => <Part key={p.section} part={p} />)}
        {step === "reading" && <p className="wait">{parts.length ? "Writing the next part…" : "The AI is reading. The first answer can take a minute…"}</p>}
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
      {company.documents.length > 0 && !busy && step !== "email" && <p><button className="link" onClick={() => explain(true)}>Check the SEC for newer reports</button></p>}
    </article>
  );
}

export default function Look({ board, pace, picked, setPicked, open, play }) {
  const [library, setLibrary] = useState({ companies: [], problem: null });
  const refresh = () => ask("/api/library").then(setLibrary).catch(() => setLibrary({ companies: [], problem: LOST }));
  useEffect(() => { refresh(); }, []);
  const chip = (c) => <button key={c.ticker} aria-pressed={c.ticker === picked} onClick={() => setPicked(c.ticker)}>{c.ticker} <small>{niceName(c.name, c.ticker)}</small></button>;
  return (
    <>
      <Search pick={setPicked} />
      {library.companies.length > 0 && <div className="saved"><h2>Ready to explain</h2><div className="chips">{library.companies.slice(0, 24).map(chip)}</div></div>}
      {!picked && <div className="saved"><h2>Most crowded</h2><div className="chips">{board.stocks.slice(0, 8).map(chip)}</div></div>}
      {!picked && library.problem && <p className="problem">{library.problem} You can still look up who owns a stock.</p>}
      {picked && <Company key={picked} ticker={picked} board={board} pace={pace} open={open} changed={refresh} play={play} />}
      <div className="limits">
        <h2>How to read this</h2>
        <ul>
          <li><b>Filings say what a fund owns, never why.</b> Only the part called "What the funds themselves say" is about their reasons. The rest is the company describing itself.</li>
          <li><b>Companies present themselves well.</b> "What could attract an investor" and "What is happening now" are their own view.</li>
          <li><b>The AI may not write numbers.</b> Sales and profit are read by code from SEC data. A sentence is removed if it has a number, has no source, or shares too few words with its source. Those checks catch many mistakes, not all.</li>
          <li><b>Short positions are missing.</b> A fund may own a stock only to balance a bet against another one.</li>
        </ul>
      </div>
    </>
  );
}
