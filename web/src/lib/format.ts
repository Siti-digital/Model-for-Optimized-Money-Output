export const usd = (x: number) =>
  (x < 0 ? "-$" : "$") + Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 0 });

export const usdCompact = (x: number) => {
  const a = Math.abs(x);
  const s = x < 0 ? "-$" : "$";
  if (a >= 1e6) return `${s}${(a / 1e6).toFixed(2)}M`;
  if (a >= 1e3) return `${s}${(a / 1e3).toFixed(0)}k`;
  return `${s}${a.toFixed(0)}`;
};

export const pct = (x: number, d = 0) => `${(x * 100).toFixed(d)}%`;

export const signed = (x: number, f: (n: number) => string) => (x > 0 ? "+" : x < 0 ? "-" : "") + f(Math.abs(x));
/** Display name for a candidate: the plain current portfolio is "Current (CI)"; its policy variants keep their label. */
/** Short policy tag: SS age, lump sum, Roth. */
export const policyTag = (p: { ss_claim_age: number; db_election: string; roth_conversion_bracket: number | null }) =>
  `SS@${p.ss_claim_age}${p.db_election === "lump_sum" ? " · lump" : ""}${p.roth_conversion_bracket ? " · Roth" : ""}`;

/** Persona note without the "ILLUSTRATIVE persona" prefix, starting with a capital. */
export const personaNote = (n: string) => {
  const s = n.replace(/^ILLUSTRATIVE persona[.:]?\s*/i, "");
  return s.charAt(0).toUpperCase() + s.slice(1);
};
