import { day, signed } from "./format.js";

function List({ title, stocks, open, empty }) {
  const most = Math.max(1, ...stocks.map((s) => Math.max(s.joined, s.left)));
  return (
    <section>
      <h2>{title}</h2>
      {!stocks.length && <p className="empty">{empty}</p>}
      <ul className="changes">
        {stocks.map((s) => (
          <li key={s.cusip}>
            <button onClick={() => open({ stock: s.cusip })} title={`${s.left} sold out, ${s.joined} bought in, ${s.funds} own it now`}>
              <span className="who"><b>{s.ticker ?? "–"}</b> <span>{s.name}</span></span>
              <span className="side out">{s.left > 0 && <><em>{s.left}</em><i style={{ width: `${(s.left / most) * 82}%` }} /></>}</span>
              <span className="side in">{s.joined > 0 && <><i style={{ width: `${(s.joined / most) * 82}%` }} /><em>{s.joined}</em></>}</span>
              <span className="net">{signed(s.joined - s.left)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function Changes({ stocks, previous, open }) {
  if (!previous) return <p className="empty">There is no earlier quarter loaded, so nothing can be said about change.</p>;
  const net = (s) => s.joined - s.left;
  const pick = (sign) => stocks.filter((s) => net(s) * sign > 0)
    .sort((a, b) => sign * (net(b) - net(a)) || b.value_usd - a.value_usd).slice(0, 20);
  return (
    <>
      <div className="legend">
        <span>Number of funds, compared with {day(previous)}:</span>
        <ul><li><i className="key out" />sold out completely</li><li><i className="key in" />bought in</li><li>last number: the difference</li></ul>
      </div>
      <div className="two">
        <List title="More funds came in" stocks={pick(1)} open={open} empty="None match." />
        <List title="More funds got out" stocks={pick(-1)} open={open} empty="None match." />
      </div>
      <p className="more">Only stocks that 3 or more funds still own are listed, so one that nearly all of them sold won't appear.</p>
    </>
  );
}
