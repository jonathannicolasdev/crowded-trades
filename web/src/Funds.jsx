import { useState } from "react";
import { STYLE_NAMES, day, money, percent, whole } from "./format.js";

const COLUMNS = [
  ["fund", "Fund"], ["style", "Style"], ["filed", "Latest filing"], ["positions", "Positions", true],
  ["shares_value", "Shares", true], ["calls_value", "Calls", true], ["puts_value", "Puts", true], ["in_top50", "In the 50 most crowded stocks", true],
];

export default function Funds({ funds, open }) {
  const [sort, setSort] = useState("in_top50");
  const isNumber = COLUMNS.find(([key]) => key === sort)[2];
  const sorted = [...funds].sort((a, b) => (isNumber ? b[sort] - a[sort] : a[sort].localeCompare(b[sort])) || a.fund.localeCompare(b.fund));
  return (
    <section aria-label="The funds">
      <div className="scroll" tabIndex={0} role="region" aria-label="Funds table, scrolls sideways">
        <table className="plain funds">
          <thead>
            <tr>{COLUMNS.map(([key, label, number]) => (
              <th key={key} scope="col" className={number ? "number" : ""} aria-sort={sort === key ? (number ? "descending" : "ascending") : undefined}>
                <button onClick={() => setSort(key)}>{label}</button>
              </th>
            ))}</tr>
          </thead>
          <tbody>
            {sorted.map((f) => (
              <tr key={f.fund}>
                <th scope="row"><button onClick={() => open({ fund: f.fund })}>{f.fund}</button></th>
                <td>{STYLE_NAMES[f.style] ?? f.style}</td>
                <td>{day(f.filed)}</td>
                <td className="number">{whole(f.positions)}</td>
                <td className="number">{money(f.shares_value)}</td>
                <td className="number">{f.calls_value ? money(f.calls_value) : "–"}</td>
                <td className="number">{f.puts_value ? money(f.puts_value) : "–"}</td>
                <td className="number meter"><i style={{ "--w": `${f.in_top50 * 100}%` }} /><span>{percent(f.in_top50, 0)}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="more">The last column always uses the ranking with every fund included. Calls and puts show the value of the shares they cover, not what the fund paid.</p>
    </section>
  );
}
