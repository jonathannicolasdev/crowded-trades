import { useEffect, useRef, useState } from "react";
import { niceName, STYLE_NAMES, day, days, filingUrl, money, percent, signed, signedPercent, whole } from "./format.js";

const CHANGE = { new: "Bought in", sold: "Sold out", unknown: "No earlier report" };
const ROLE = { original: "Full report", restatement: "Corrected full report", "new holdings": "Added positions", unknown: "Amendment, type missing" };

function Source({ cik, accessions }) {
  return accessions.split(", ").map((a, i) => (
    <a key={a} href={filingUrl(cik, a)} target="_blank" rel="noreferrer">{i ? `Filing ${i + 1}` : "Filing"}</a>
  ));
}

function Stock({ stock, info, open, pace, why }) {
  const now = info.owners.filter((o) => o.shares);
  const gone = info.owners.filter((o) => !o.shares && o.comparable);
  const alone = (shares) => shares / ((stock.adv * pace) / 100);
  return (
    <>
      <p className="facts">
        <span><b>{days(alone(stock.shares))}</b> days for all to sell</span><span><b>{stock.funds}</b> funds own it</span><span><b>{signed(stock.funds_change)}</b> since last quarter</span>
        <span><b>{money(stock.value_usd)}</b> held</span><span><b>{Math.round(stock.score * 100)}</b> crowding score</span>
      </p>
      {stock.maybe_split && <p className="hint">The company probably split its shares, so changes in share counts mean nothing here.</p>}
      <p className="hint">{whole(stock.shares)} shares ÷ ({whole(Math.round(stock.adv))} traded on an average day × {pace}%) = {days(alone(stock.shares))} days</p>
      <p><button className="main" onClick={() => why(stock.ticker)}>Why do they own it?</button></p>
      <h3>Who owns it</h3>
      <div className="scroll"><table className="plain">
        <thead><tr><th scope="col">Fund</th><th scope="col" className="number">Size in fund</th><th scope="col" className="number">Value</th><th scope="col" className="number">Shares</th><th scope="col" className="number">Days alone</th><th scope="col" className="number">Change</th><th scope="col">Filed</th><th scope="col">Source</th></tr></thead>
        <tbody>{now.map((o) => (
          <tr key={o.fund}>
            <th scope="row"><button onClick={() => open({ fund: o.fund })}>{o.fund}</button></th>
            <td className="number">{percent(o.weight, o.weight < 0.001 ? 2 : 1)}</td><td className="number">{money(o.value_usd)}</td><td className="number">{whole(o.shares)}</td><td className="number">{days(alone(o.shares))}</td>
            <td className="number">{CHANGE[o.status] ?? signedPercent(o.shares / o.shares_before - 1)}</td>
            <td>{day(o.last_filed)}</td><td><Source cik={o.cik} accessions={o.accessions} /></td>
          </tr>
        ))}</tbody>
      </table></div>
      {gone.length > 0 && <p><b>Sold out this quarter:</b> {gone.map((o) => o.fund).join(", ")}</p>}
      {info.options.length > 0 && <>
        <h3>Options, not counted above</h3>
        <div className="scroll"><table className="plain">
          <thead><tr><th scope="col">Fund</th><th scope="col">Kind</th><th scope="col" className="number">Shares covered</th><th scope="col" className="number">Value of those shares</th><th scope="col">Filed</th></tr></thead>
          <tbody>{info.options.map((o) => (
            <tr key={o.fund + o.kind}><th scope="row">{o.fund}</th><td>{o.kind === "PUT" ? "Put" : "Call"}</td><td className="number">{whole(o.amount)}</td><td className="number">{money(o.value_usd)}</td><td>{day(o.last_filed)}</td></tr>
          ))}</tbody>
        </table></div>
        <p className="hint">A put gains when the stock falls, and a call gains when it rises. The value isn't what the fund paid.</p>
      </>}
    </>
  );
}

function Fund({ fund, info, open, ranked }) {
  const part = (kinds) => info.holdings.filter((h) => kinds.includes(h.kind));
  const table = (rows, options) => (
    <div className="scroll"><table className="plain">
      <thead><tr><th scope="col">Company</th>{options ? <th scope="col">Kind</th> : <th scope="col" className="number">Size in fund</th>}<th scope="col" className="number">Value</th><th scope="col">Filed</th></tr></thead>
      <tbody>{rows.map((h) => (
        <tr key={h.cusip + h.kind}>
          <th scope="row">{ranked.has(h.cusip) ? <button onClick={() => open({ stock: h.cusip })}>{h.ticker ?? h.name} <small>{niceName(h.name, h.ticker)}</small></button> : <>{h.ticker ?? h.name} <small>{niceName(h.name, h.ticker)}</small></>}</th>
          {options ? <td>{h.kind === "PUT" ? "Put" : "Call"}</td> : <td className="number">{percent(h.weight)}</td>}
          <td className="number">{money(h.value_usd)}</td><td>{day(h.last_filed)}</td>
        </tr>
      ))}</tbody>
    </table></div>
  );
  const shares = part(["SHARES"]), options = part(["PUT", "CALL"]);
  return (
    <>
      <p className="facts">
        <span><b>{money(fund.shares_value)}</b> in shares</span><span><b>{whole(fund.positions)}</b> positions</span>
        <span><b>{percent(fund.in_top50, 0)}</b> in the 50 most crowded</span>
      </p>
      <h3>Filings used</h3>
      <ul className="filings">{info.filings.map((f) => (
        <li key={f.accession}><a href={filingUrl(f.cik, f.accession)} target="_blank" rel="noreferrer">{day(f.filing_date)}</a> {ROLE[f.role]}{f.status === "used" ? "" : ` (${f.status})`}{f.hides_positions ? ". Some positions were kept confidential" : ""}</li>
      ))}</ul>
      <h3>Largest share positions</h3>{table(shares)}
      {options.length > 0 && <><h3>Largest options</h3>{table(options, true)}</>}
    </>
  );
}

export default function Details({ item, board, pace, open, close, why }) {
  const dialog = useRef(null);
  const [info, setInfo] = useState(null);
  const [failed, setFailed] = useState(false);
  const stock = item.stock && board.stocks.find((s) => s.cusip === item.stock);
  const fund = item.fund && board.funds.find((f) => f.fund === item.fund);
  const ranked = useRef(new Set(board.stocks.map((s) => s.cusip))).current;

  useEffect(() => { if (!dialog.current.open) dialog.current.showModal(); }, []);
  useEffect(() => {
    let current = true;
    setInfo(null); setFailed(false); dialog.current.scrollTop = 0;
    fetch(stock ? `/api/stocks/${stock.cusip}` : `/api/funds/${encodeURIComponent(fund.fund)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject())).then((d) => current && setInfo(d)).catch(() => current && setFailed(true));
    return () => { current = false; };
  }, [item]);

  return (
    <dialog ref={dialog} onClose={close} onClick={(e) => e.target === dialog.current && dialog.current.close()} aria-labelledby="details-title">
      <div className="inside">
        <button className="close" onClick={() => dialog.current.close()}>Close</button>
        <h2 id="details-title">{stock ? stock.name : fund.fund}</h2>
        <p className="sub">{stock ? `${stock.ticker ?? "No ticker"} · filed as ${stock.filed_name} · CUSIP ${stock.cusip}` : STYLE_NAMES[fund.style] ?? fund.style} · held on {day(board.quarter)}</p>
        {failed && <p role="alert">The details didn't load. Check that python app.py is still running.</p>}
        {!info && !failed && <p>Loading…</p>}
        {info && (stock && info.owners ? <Stock stock={stock} info={info} open={open} pace={pace} why={why} /> : fund && info.holdings ? <Fund fund={fund} info={info} open={open} ranked={ranked} /> : null)}
        <p className="hint">Short positions are missing from these filings.</p>
      </div>
    </dialog>
  );
}
