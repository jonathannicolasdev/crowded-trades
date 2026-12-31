// How much of a day's trading the funds can be. An assumption, so it is always in view and easy to change.
export default function Pace({ pace, setPace }) {
  return (
    <select value={pace} onChange={(e) => setPace(Number(e.target.value))} aria-label="Share of a day's trading">
      {[5, 10, 20, 30, 50].map((n) => <option key={n} value={n}>{n}%</option>)}
    </select>
  );
}
