export const percent = (v, digits = 1) => (v == null ? "–" : `${(v * 100).toFixed(digits)}%`);
export const signedPercent = (v) => (v == null ? "–" : `${v > 0 ? "+" : ""}${Math.round(v * 100).toLocaleString()}%`);
export const signed = (n) => (n == null ? "–" : n > 0 ? `+${n}` : n < 0 ? `−${-n}` : "0");
export const whole = (n) => (n == null ? "–" : n.toLocaleString("en-US"));
export const days = (n) => (n == null ? "–" : n < 0.1 ? "<0.1" : n < 100 ? n.toFixed(1) : whole(Math.round(n)));
export const money = (v) => {
  if (v == null) return "–";
  if (v >= 1e9) return `$${(v / 1e9).toFixed(v >= 1e11 ? 0 : 1)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${Math.round(v).toLocaleString("en-US")}`;
};
export const day = (iso) =>
  iso ? new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "–";
export const filingUrl = (cik, accession) =>
  `https://www.sec.gov/Archives/edgar/data/${cik}/${accession.replaceAll("-", "")}/${accession}-index.htm`;

// Shades for "how big is this position?", smallest first.
export const STEPS = [0, 0.005, 0.01, 0.02, 0.05, 0.1];
export const STEP_LABELS = ["under 0.5%", "0.5–1%", "1–2%", "2–5%", "5–10%", "over 10%"];
export const step = (weight) => STEPS.findLastIndex((from) => weight >= from);

export const STYLES = ["stock picker", "activist", "macro", "multi-manager", "quant"];
export const STYLE_NAMES = {
  "stock picker": "Stock pickers", activist: "Activists", macro: "Macro", "multi-manager": "Multi-managers", quant: "Quant",
};
export const BROAD = ["multi-manager", "quant"];
