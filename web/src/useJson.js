import { useEffect, useState } from "react";

export function useJson(url) {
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
