import { ChevronDown } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { pct } from "../lib/format";
import type { AssumptionMethod, Product } from "../lib/types";
import { Badge } from "./ui";

export const CATEGORY_ORDER = [
  "Cash",
  "US equity",
  "International equity",
  "Sector & factor equity",
  "Real estate",
  "Core bonds",
  "Credit",
  "International bonds",
  "Municipal bonds",
  "Balanced",
  "Gold & commodities",
  "Alternatives",
  "Digital assets",
  "Annuities & insurance",
  "Annuities",
  "Bank & government savings",
  "Legacy & concentrated",
];

export const catOf = (p: Product) => p.category || "Other";

export function groupByCategory(products: Product[]): [string, Product[]][] {
  const m = new Map<string, Product[]>();
  for (const p of products) {
    const c = catOf(p);
    if (!m.has(c)) m.set(c, []);
    m.get(c)!.push(p);
  }
  const rank = (c: string) => {
    const i = CATEGORY_ORDER.indexOf(c);
    return i < 0 ? CATEGORY_ORDER.length : i;
  };
  return [...m.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
}

export function methodBadge(p: Product) {
  const a = p.assumptions;
  if (!a) return <Badge tone="muted">model assumption</Badge>;
  if (a.method === "jpm") return <Badge tone="accent">J.P. Morgan</Badge>;
  if (a.method === "provider") {
    const name = (a.provider ?? "Other firm").replace(/\s+\d{4}.*$/, "");
    return <Badge tone="good">{name}</Badge>;
  }
  if (a.method === "contractual") return <Badge tone="warn">Contractual</Badge>;
  return <Badge tone="muted">CAPM{typeof a.beta === "number" ? ` β ${a.beta.toFixed(2)}` : ""}</Badge>;
}

const num = (v: unknown) => (typeof v === "number" ? v : undefined);

export function describeAssumptions(p: Product): string[] {
  const a = p.assumptions;
  if (!a) return ["No sourced assumption: return and volatility are model assumptions."];
  const out: string[] = [];
  if (a.method === "jpm") {
    out.push("Return and volatility come from the J.P. Morgan 2027 Long-Term Capital Market Assumptions.");
    if (a.blend) out.push("Blend of J.P. Morgan asset classes: " + Object.entries(a.blend).map(([k, v]) => `${pct(v, 0)} ${k.replace(/_/g, " ")}`).join(", ") + ".");
    if (a.class) out.push(`J.P. Morgan class: ${a.class}.`);
  } else if (a.method === "provider") {
    out.push(`Return and volatility come from ${a.provider ?? "another firm"}${a.as_of ? ` (as of ${a.as_of}` : ""}${a.horizon ? `${a.as_of ? ", " : " ("}horizon ${a.horizon}` : ""}${a.as_of || a.horizon ? ")" : ""}.`);
    if (a.document) out.push(`Document: ${a.document}.`);
    if (num(a.compound) !== undefined) out.push(`Compound return ${pct(a.compound!, 2)}${num(a.arithmetic) !== undefined ? `, arithmetic ${pct(a.arithmetic!, 2)}` : ""}.`);
  } else if (a.method === "contractual") {
    out.push(`Return is the contractual rate${num(a.rate) !== undefined ? ` of ${pct(a.rate!, 2)}` : ""}, not a market forecast.`);
  } else {
    out.push("Return is derived with CAPM from the product's own price history, not from a published forecast.");
    if (a.proxy_ticker) out.push(`Proxy ticker ${a.proxy_ticker}${a.window ? `, ${a.window}` : ""}.`);
    if (num(a.beta) !== undefined) out.push(`Beta to US large cap ${a.beta!.toFixed(2)}${num(a.corr_us_large_cap) !== undefined ? `, correlation ${a.corr_us_large_cap!.toFixed(2)}` : ""}.`);
  }
  if (num(a.volatility) !== undefined) out.push(`Volatility ${pct(a.volatility!, 1)}.`);
  if (a.correlation_proxy) out.push(`Correlations use the proxy ${String(a.correlation_proxy).replace(/_/g, " ")}.`);
  if (a.note) out.push(a.note);
  return out;
}

export function matches(p: Product, q: string) {
  if (!q) return true;
  const s = q.toLowerCase();
  return [p.id, p.name, p.representative_fund ?? ""].some((x) => x.toLowerCase().includes(s));
}

export const FILTERS: { key: AssumptionMethod; label: string }[] = [
  { key: "jpm", label: "J.P. Morgan" },
  { key: "provider", label: "Other firm" },
  { key: "contractual", label: "Contractual" },
  { key: "capm", label: "CAPM" },
];

/** Searchable product select, grouped by category, for 100+ products. */
export function ProductPicker({
  label,
  value,
  products,
  onChange,
}: {
  label?: string;
  value: string;
  products: Product[];
  onChange: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [open]);
  const cur = products.find((p) => p.id === value);
  const groups = useMemo(() => groupByCategory(products.filter((p) => matches(p, q.trim()))), [products, q]);
  return (
    <div className="relative block" ref={ref}>
      {label && <span className="label">{label}</span>}
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className={(label ? "mt-1.5 " : "") + "flex w-full items-center justify-between gap-2 rounded-lg border border-line/[0.07] bg-ink-850 px-2.5 py-2 text-left text-sm text-ink-100 hover:border-line/15"}
      >
        <span className="truncate">{cur ? `${cur.id} · ${cur.name}` : value}</span>
        <ChevronDown size={14} className="shrink-0 text-ink-400" />
      </button>
      {open && (
        <div className="absolute left-0 z-30 mt-1 w-[min(420px,90vw)] rounded-xl border border-line/10 bg-ink-850 p-2 shadow-2xl">
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search id, name or ticker"
            className="mb-2 w-full rounded-lg border border-line/[0.07] bg-ink-900 px-2.5 py-1.5 text-sm text-ink-100 outline-none focus:border-eq/60"
          />
          <div className="max-h-72 overflow-y-auto">
            {groups.length === 0 && <div className="px-2 py-3 text-xs text-ink-500">No matches.</div>}
            {groups.map(([cat, list]) => (
              <div key={cat}>
                <div className="sticky top-0 bg-ink-850 px-2 py-1 text-[11px] font-semibold text-ink-400">{cat}</div>
                {list.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => {
                      onChange(p.id);
                      setOpen(false);
                      setQ("");
                    }}
                    className={"block w-full truncate rounded-md px-2 py-1.5 text-left text-xs hover:bg-line/5 " + (p.id === value ? "text-eq" : "text-ink-200")}
                  >
                    <span className="font-semibold">{p.id}</span> · {p.name}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
