import { useEffect, useMemo, useState } from "react";
import { STEP_LABELS, STYLES, STYLE_NAMES, days, money, percent, shortFund, signed, step, whole } from "./format.js";

const PAGE = 40;
const COLUMNS = {
  place: ["Crowding", (a, b) => a.place - b.place],
  funds: ["Funds", (a, b) => b.funds - a.funds],
  funds_change: ["Change", (a, b) => (b.funds_change ?? -99) - (a.funds_change ?? -99)],
  avg_weight: ["Avg size", (a, b) => b.avg_weight - a.avg_weight],
  days_to_sell: ["Days to sell", (a, b) => b.days_to_sell - a.days_to_sell],
};
const STATUS = { new: "Bought this quarter", sold: "Sold out this quarter", held: "Also held last quarter", unknown: "No earlier report to compare" };

export default function Matrix({ stocks, total, funds, open, searching }) {
  const [sort, setSort] = useState("place");
  const [limit, setLimit] = useState(PAGE);
  const [tip, setTip] = useState(null);
  const [column, setColumn] = useState(null);
  useEffect(() => setLimit(PAGE), [stocks, sort]);
  const sorted = useMemo(() => [...stocks].sort((a, b) => COLUMNS[sort][1](a, b) || a.place - b.place), [stocks, sort]);
  const groups = STYLES.map((style) => [style, funds.filter((f) => f.style === style).length]).filter(([, n]) => n);
  const starts = new Set(funds.filter((f, i) => i && funds[i - 1].style !== f.style).map((f) => f.fund));

  const hover = (event, stock, fund) => {
    const cell = stock.cells[fund.fund];
    const box = event.currentTarget.getBoundingClientRect();
    setColumn(fund.fund);
    setTip({ stock, fund, cell, x: box.left + box.width / 2, y: box.top });
  };
  const leave = () => { setTip(null); setColumn(null); };

  return (
    <section aria-label="Who owns what">
      <p className="how">Each row is a company and each column is a fund. A filled square means that fund owns that company. Click a company for the details.</p>
      <div className="legend">
        <span>How big it is for the fund:</span>
        <ul>
          {STEP_LABELS.map((label, i) => <li key={label}><i className={`cell s${i}`} />{label}</li>)}
          <li><i className="cell s2 new" />bought this quarter</li>
          <li><i className="cell sold" />sold out</li>
        </ul>
      </div>
      <div className="scroll" tabIndex={0} role="region" aria-label="Ownership table, scrolls sideways" onScroll={leave}>
        <table className="matrix" onMouseLeave={leave}>
          <thead>
            <tr className="groups">
              <td className="name" />
              <td colSpan={5} />
              {groups.map(([style, n]) => <th key={style} colSpan={n} scope="colgroup"><span>{n > 2 ? STYLE_NAMES[style] : ""}</span></th>)}
            </tr>
            <tr>
              <th className="name" scope="col">Company</th>
              {Object.entries(COLUMNS).map(([key, [label]]) => (
                <th key={key} scope="col" className="number" aria-sort={sort === key ? (key === "place" ? "ascending" : "descending") : undefined}>
                  <button onClick={() => setSort(key)} title={`Sort by ${label.toLowerCase()}`}>{label}</button>
                </th>
              ))}
              {funds.map((f) => (
                <th key={f.fund} scope="col" className={`fund ${starts.has(f.fund) ? "start" : ""} ${column === f.fund ? "lit" : ""}`}>
                  <button onClick={() => open({ fund: f.fund })}>{shortFund(f.fund)}</button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.slice(0, limit).map((s) => (
              <tr key={s.cusip}>
                <th scope="row" className="name">
                  <button onClick={() => open({ stock: s.cusip })}><b>{s.ticker ?? "–"}</b> <span>{s.name}</span></button>
                </th>
                <td className="number score"><span>{Math.round(s.score * 100)}</span></td>
                <td className="number">{s.funds}</td>
                <td className="number">{signed(s.funds_change)}</td>
                <td className="number">{percent(s.avg_weight)}</td>
                <td className="number">{days(s.days_to_sell)}</td>
                {funds.map((f) => {
                  const cell = s.cells[f.fund];
                  const kind = !cell ? "" : cell[1] === "sold" ? "sold" : `s${step(cell[0])} ${cell[1] === "new" ? "new" : ""}`;
                  return (
                    <td key={f.fund} className={`hit ${starts.has(f.fund) ? "start" : ""}`}
                      onMouseEnter={(e) => (cell ? hover(e, s, f) : (setTip(null), setColumn(f.fund)))} onClick={() => open({ stock: s.cusip })}>
                      <i className={`cell ${kind}`} />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {!sorted.length && <p className="empty">No match. Only stocks held by 3 or more of these funds are listed.</p>}
      </div>
      <p className="more">
        Showing {whole(Math.min(limit, sorted.length))} of {whole(sorted.length)}{searching ? ` matches in ${whole(total)} stocks` : " stocks"}
        {limit < sorted.length && <button onClick={() => setLimit(limit + PAGE)}>Show {Math.min(PAGE, sorted.length - limit)} more</button>}
      </p>
      {tip && (
        <div className="tip" role="tooltip" style={{ left: Math.min(Math.max(tip.x, 130), window.innerWidth - 130), top: tip.y }}>
          <b>{tip.cell[1] === "sold" ? "Sold out" : percent(tip.cell[0], tip.cell[0] < 0.001 ? 2 : 1)}</b>
          <span>{tip.fund.fund} · {tip.stock.ticker ?? tip.stock.name}</span>
          <span>{STATUS[tip.cell[1]]}</span>
          {tip.cell[0] != null && <span>About {money(tip.cell[0] * tip.fund.shares_value)}</span>}
        </div>
      )}
    </section>
  );
}
