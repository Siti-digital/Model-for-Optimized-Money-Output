import type { Trace } from "./types";

/** Plain-language names for mixes and plans. The engine labels mixes by their full
 *  weight list ("EQ 21 / MID 6 / ..."), which is exact but unreadable in a headline. */

type MixLike = { id: string; label: string; is_ci: boolean; weights: Record<string, number>; type?: string; name?: string };

const equityIds = (trace: Trace) => new Set(trace.inputs.products.filter((p) => p.asset_class === "equity").map((p) => p.id));

export function stockShare(trace: Trace, w: Record<string, number>): number {
  const eq = equityIds(trace);
  return Object.entries(w).reduce((s, [k, v]) => s + (eq.has(k) ? v : 0), 0);
}

/** Weights of the end point of a glide path, parsed from its label ("Glide A -> B over 10y"). */
function glideEnd(label: string): Record<string, number> | null {
  const m = label.match(/->\s*(.+?)\s+over\s+(\d+)y/);
  if (!m) return null;
  const w: Record<string, number> = {};
  for (const part of m[1].split(" / ")) {
    const [id, v] = part.trim().split(/\s+/);
    if (id && v && !Number.isNaN(+v)) w[id] = +v / 100;
  }
  return w;
}

const pctStr = (x: number) => `${Math.round(x * 100)}%`;

function friendlyMixName(raw: string): string {
  return raw
    .replace(/^Resampled frontier (\d+)/, "Efficient mix $1")
    .replace(/ -> /g, " → ")
    .replace(/\bF(\d+)\b/g, "efficient mix $1")
    .replace(/\bH(\d+)\b/g, "house model $1")
    .replace(/^House (\d+) · /, "House model: ")
    .replace(/^Glide /, "Glide path from ")
    .replace(/ · \+0\.00% spend/, "")
    .replace(/ · \+([\d.]+)% spend/, " (+$1% spending)");
}

/** Short, readable name of a mix, e.g. "Glide path: 63% → 38% stocks over 10 years". */
export function mixName(trace: Trace, mixId: string): string {
  const m = trace.optimizer.mixes.find((x) => x.id === mixId) as MixLike | undefined;
  if (!m) return mixId;
  if (m.is_ci) return "Today's portfolio";
  const s = stockShare(trace, m.weights);
  if (m.type === "glide") {
    const end = glideEnd(m.label);
    const yrs = m.label.match(/over\s+(\d+)y/)?.[1];
    if (end) return `Glide path: ${pctStr(s)} → ${pctStr(stockShare(trace, end))} stocks${yrs ? ` over ${yrs} years` : ""}`;
  }
  const base = m.name ? friendlyMixName(m.name) : "Mix";
  return `${base} · ${pctStr(s)} stocks`;
}

/** Name of a candidate plan (mix + retirement choices). */
export function planName(trace: Trace, candidateId: string | null | undefined): string {
  if (!candidateId) return "–";
  const c = trace.optimizer.candidates.find((x) => x.id === candidateId);
  if (!c) return candidateId;
  if (c.is_ci) return "Today's portfolio";
  return mixName(trace, c.mix_id);
}

/** Replace long weight-list labels inside engine sentences with the short mix name. */
export function tidyText(trace: Trace, text: string): string {
  let out = text;
  const mixes = [...trace.optimizer.mixes].sort((a, b) => b.label.length - a.label.length);
  for (const m of mixes) {
    if (m.is_ci || m.label.length < 25) continue;
    if (out.includes(m.label)) out = out.split(m.label).join(`“${mixName(trace, m.id)}”`);
  }
  return out;
}
