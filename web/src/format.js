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
export const usd = (v) => (v < 0 ? "−" : "") + Math.abs(v).toLocaleString("en-US", { style: "currency", currency: "USD" });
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

export const shortFund = (name) =>
  [" (DME Capital)", " Fund Management", " Family Office", " Advisors"].reduce((n, end) => n.replace(end, ""), name);

export const duration = (n) => {
  const [count, unit] = n < 60 ? [Math.round(n / 5), "week"] : n < 252 ? [Math.round(n / 21), "month"] : [Math.round((n / 252) * 10) / 10, "year"];
  return `about ${count === 1 ? "a" : count} ${unit}${count === 1 ? "" : "s"}`;
};

// Filings often have names like "CAMDEN PPTY TR". Only the look changes: the details show the filed name.
const WORDS = {
  hldgs: "Holdings", hldg: "Holding", hldngs: "Holdings", ppty: "Property", pptys: "Properties", matls: "Materials", tr: "Trust", intl: "International",
  svcs: "Services", svc: "Service", mfg: "Manufacturing", pharmaceuticls: "Pharmaceuticals", pete: "Petroleum", finl: "Financial", fin: "Financial", grp: "Group",
  tech: "Tech", technologys: "Technologies", mkts: "Markets", mtrs: "Motors", cos: "Companies", labs: "Labs", sys: "Systems", engr: "Engineering", res: "Resources",
  amer: "America", natl: "National", cmnty: "Community", rlty: "Realty", rty: "Realty", ins: "Insurance", inds: "Industries", ltd: "Ltd", plc: "PLC", llc: "LLC", nv: "NV", sa: "SA", ag: "AG", lp: "LP", usa: "USA", us: "US",
};
const SMALL = ["of", "and", "the", "for", "in"];
export const niceName = (name, ticker) => {
  const words = name.replace(/\s+/g, " ").trim().replace(/[,.]?\s+(inc|corp|corporation|incorporated|co|new|del|com)\.?$/i, "").replace(/[,.]?\s+(inc|corp|corporation|incorporated|co)\.?$/i, "").replace(/\s+&$/, "").split(" ");
  if (name !== name.toUpperCase()) return words.join(" ");
  return words.map((word, i) => {
    const low = word.toLowerCase();
    if (WORDS[low]) return WORDS[low];
    if (i && SMALL.includes(low)) return low;
    if ((word === ticker && word.length <= 3) || word.includes("&") || /\d/.test(word) || (word.length <= 4 && !/[AEIOUY]/.test(word))) return word;
    return low.replace(/(^|[-/'.])([a-z])/g, (all, before, letter) => (before === "'" ? all : before + letter.toUpperCase())).replace(/^Mc([a-z])/, (_, letter) => "Mc" + letter.toUpperCase());
  }).join(" ");
};
