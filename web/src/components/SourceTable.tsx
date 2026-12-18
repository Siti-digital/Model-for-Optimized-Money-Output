import { ExternalLink } from "lucide-react";
import { pct } from "../lib/format";
import type { SourceEntry, SourceFlags, SourcedProduct } from "../lib/agentTypes";
import { Badge } from "./ui";

const fmt = (v: number | number[], field: string) =>
  Array.isArray(v) ? v.map((x) => pct(x, 1)).join(" / ") : pct(v, field === "expense_ratio" || field === "front_load" ? 3 : 2);

const host = (u: string) => {
  try {
    return new URL(u).hostname.replace(/^www\./, "");
  } catch {
    return u;
  }
};

const LABEL: Record<string, string> = {
  expense_ratio: "Expense ratio",
  dividend_yield: "Dividend yield",
  front_load: "Front load",
  exit_charge: "Exit charge",
  surrender_schedule: "Surrender schedule",
  "guarantee.rate": "Guarantee rate",
};

/** One numeric field: every source's value with its link and date, the value used, and the flags. */
export function FieldSources({
  field,
  entries,
  used,
  rule,
  flags,
  previous,
}: {
  field: string;
  entries: SourceEntry[];
  used: number | number[];
  rule?: string;
  flags?: SourceFlags;
  previous?: number | number[] | null;
}) {
  return (
    <div className="rounded-lg border border-line/[0.06] bg-ink-850/60 p-3">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-ink-100">{LABEL[field] ?? field}</span>
        <span className="num text-xs text-ink-100">
          used {fmt(used, field)}
          {previous != null && <span className="text-ink-400"> (was {fmt(previous, field)})</span>}
        </span>
        {rule && <Badge tone="muted">{rule}</Badge>}
        {flags?.disagreement && <Badge tone="warn">sources disagree by {pct(flags.spread, 0)}</Badge>}
        {flags?.low_confidence && <Badge tone="bad">low confidence</Badge>}
        {flags && !flags.disagreement && !flags.low_confidence && <Badge tone="good">sources agree</Badge>}
      </div>
      <ul className="space-y-1">
        {entries.map((e, i) => (
          <li key={i} className="grid grid-cols-[72px_minmax(0,1fr)_auto] items-baseline gap-x-2 text-[11px]">
            <span className="num text-ink-100">{fmt(e.value, field)}</span>
            <a href={e.url} target="_blank" rel="noreferrer" className="flex min-w-0 items-center gap-1 text-eq hover:underline" title={e.url}>
              <span className="truncate">
                {e.source} <span className="text-ink-500">({host(e.url)})</span>
              </span>
              <ExternalLink size={10} className="shrink-0" />
            </a>
            <span className="num text-ink-500">
              {e.retrieved}
              {e.verified_in_text === false ? " · not matched in text" : ""}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** All per-source fields of a product that carries a `sources` block. */
export function SourcesBlock({ p }: { p: SourcedProduct & Record<string, unknown> }) {
  const src = p.sources;
  if (!src || Object.keys(src).length === 0) return null;
  return (
    <div>
      <div className="label">Per-source numbers</div>
      <div className="mt-1.5 space-y-2">
        {Object.entries(src).map(([f, entries]) => (
          <FieldSources
            key={f}
            field={f}
            entries={entries}
            used={(f.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], p) as number | number[] | undefined) ?? entries[0].value}
            rule={p.value_rule?.[f]}
            flags={p.source_flags?.[f]}
          />
        ))}
      </div>
    </div>
  );
}
