import { ChevronDown, Landmark, Plus, RotateCcw, Search, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Card, CardTitle, NumberField, Toggle } from "./ui";
import { catOf, groupByCategory } from "./ProductCatalogue";
import type { Policy, Product } from "../lib/types";

/** Validation messages for the editable policy (empty = fine). */
export function policyErrors(p: Policy): string[] {
  const e: string[] = [];
  const intl = p.international_share_of_equity;
  if (intl.min > intl.max) e.push("International share of equity: minimum is above maximum.");
  if (p.core.max_weight <= 0) e.push("Core max weight must be above 0%.");
  if (p.core.min_total > 1 || p.core.min_total < 0) e.push("Minimum core total must be between 0% and 100%.");
  if (p.satellite_max_weight > p.satellite_total_max && p.satellite_total_max > 0)
    e.push("Max per satellite is above the max for all satellites together.");
  if (p.min_position > p.satellite_max_weight && p.satellite_max_weight > 0)
    e.push("Minimum position is above the max per satellite.");
  return e;
}

function useOutsideClose(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  return ref;
}

const match = (p: Product, q: string) =>
  !q || [p.id, p.name, p.representative_fund ?? ""].some((x) => x.toLowerCase().includes(q.toLowerCase()));

/** Searchable multi-select of products, grouped by category. */
function ProductMultiSelect({
  label,
  value,
  products,
  onChange,
}: {
  label: string;
  value: string[];
  products: Product[];
  onChange: (ids: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const ref = useOutsideClose(open, () => setOpen(false));
  const groups = useMemo(() => groupByCategory(products.filter((p) => match(p, q.trim()))), [products, q]);
  const set = new Set(value);
  const toggle = (id: string) => onChange(set.has(id) ? value.filter((v) => v !== id) : [...value, id]);
  const known = new Set(products.map((p) => p.id));
  return (
    <div className="relative" ref={ref}>
      <span className="label">{label}</span>
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 rounded-lg border border-line/[0.07] bg-ink-850 p-2">
        {value.map((id) => (
          <span
            key={id}
            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] ring-1 ring-inset ${known.has(id) ? "bg-eq/10 text-eq ring-eq/25" : "bg-ci/10 text-ci ring-ci/25"}`}
            title={known.has(id) ? products.find((p) => p.id === id)?.name : "Not in the product list"}
          >
            {id}
            <button type="button" onClick={() => toggle(id)} aria-label={`Remove ${id}`} className="opacity-70 hover:opacity-100">
              <X size={11} />
            </button>
          </span>
        ))}
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className="ml-auto flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] text-ink-300 hover:bg-line/5"
        >
          Add / remove <ChevronDown size={12} />
        </button>
      </div>
      {open && (
        <div className="absolute left-0 z-30 mt-1 w-[min(460px,92vw)] rounded-xl border border-line/10 bg-ink-850 p-2 shadow-2xl">
          <div className="relative mb-2">
            <Search size={13} className="pointer-events-none absolute left-2.5 top-2.5 text-ink-400" />
            <input
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search id, name or ticker"
              className="w-full rounded-lg border border-line/[0.07] bg-ink-900 py-1.5 pl-8 pr-2.5 text-sm text-ink-100 outline-none focus:border-eq/60"
            />
          </div>
          <div className="max-h-72 overflow-y-auto">
            {groups.length === 0 && <div className="px-2 py-3 text-xs text-ink-500">No matches.</div>}
            {groups.map(([cat, list]) => (
              <div key={cat}>
                <div className="sticky top-0 bg-ink-850 px-2 py-1 text-[11px] font-semibold text-ink-400">{cat}</div>
                {list.map((p) => (
                  <label key={p.id} className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-xs text-ink-200 hover:bg-line/5">
                    <input type="checkbox" checked={set.has(p.id)} onChange={() => toggle(p.id)} className="accent-[#6d8cff]" />
                    <span className="truncate">
                      <span className="font-semibold">{p.id}</span> · {p.name}
                    </span>
                  </label>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function CategoryChips({
  label,
  value,
  categories,
  onChange,
}: {
  label: string;
  value: string[];
  categories: string[];
  onChange: (v: string[]) => void;
}) {
  const options = categories.filter((c) => !value.includes(c));
  return (
    <div>
      <span className="label">{label}</span>
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 rounded-lg border border-line/[0.07] bg-ink-850 p-2">
        {value.length === 0 && <span className="text-[11px] text-ink-500">none</span>}
        {value.map((c) => (
          <span key={c} className="inline-flex items-center gap-1 rounded-full bg-bad/10 px-2 py-0.5 text-[11px] text-bad ring-1 ring-inset ring-bad/25">
            {c}
            <button type="button" onClick={() => onChange(value.filter((v) => v !== c))} aria-label={`Remove ${c}`} className="opacity-70 hover:opacity-100">
              <X size={11} />
            </button>
          </span>
        ))}
        <select
          value=""
          onChange={(e) => e.target.value && onChange([...value, e.target.value])}
          className="ml-auto rounded-md border border-line/[0.07] bg-ink-900 px-1.5 py-0.5 text-[11px] text-ink-300 outline-none"
        >
          <option value="">+ exclude a category</option>
          {options.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}

/** Small inline number input (percent or integer) used in compact tables. */
function MiniNumber({ value, kind, step, min, max, onChange, label }: { value: number; kind: "pct" | "int"; step?: number; min?: number; max?: number; onChange: (n: number) => void; label: string }) {
  const shown = kind === "pct" ? +(value * 100).toFixed(4) : value;
  return (
    <span className="inline-flex items-center rounded-md border border-line/[0.07] bg-ink-900 px-2 focus-within:border-eq/60">
      <input
        type="number"
        aria-label={label}
        value={Number.isFinite(shown) ? shown : 0}
        step={step ?? 1}
        onChange={(e) => {
          const n = parseFloat(e.target.value);
          if (Number.isNaN(n)) return;
          let v = kind === "pct" ? n / 100 : n;
          if (min != null && v < min) v = min;
          if (max != null && v > max) v = max;
          onChange(v);
        }}
        className="num w-14 bg-transparent py-1 text-right text-xs text-ink-100 outline-none"
      />
      {kind === "pct" && <span className="num ml-0.5 text-xs text-ink-400">%</span>}
    </span>
  );
}

function AddCategory({ options, placeholder, onAdd }: { options: string[]; placeholder: string; onAdd: (c: string) => void }) {
  return (
    <select
      value=""
      onChange={(e) => e.target.value && onAdd(e.target.value)}
      className="rounded-md border border-line/[0.07] bg-ink-900 px-2 py-1 text-[11px] text-ink-300 outline-none"
    >
      <option value="">{placeholder}</option>
      {options.map((c) => (
        <option key={c} value={c}>
          {c}
        </option>
      ))}
    </select>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-line/[0.05] bg-ink-850/40 p-4">
      <div className="label mb-3 text-eq">{title}</div>
      {children}
    </section>
  );
}

export function PolicyCard({
  policy,
  enabled,
  products,
  onChange,
  onEnabled,
  onReset,
}: {
  policy: Policy;
  enabled: boolean;
  products: Product[];
  onChange: (p: Policy) => void;
  onEnabled: (on: boolean) => void;
  onReset: () => void;
}) {
  const categories = useMemo(() => [...new Set([...products.map(catOf), ...Object.keys(policy.category_caps), ...Object.keys(policy.category_min_risk_level)])]
    .filter((c) => !c.startsWith("_"))
    .sort(), [products, policy.category_caps, policy.category_min_risk_level]);
  const errors = enabled ? policyErrors(policy) : [];
  const intl = policy.international_share_of_equity;
  const upd = (patch: Partial<Policy>) => onChange({ ...policy, ...patch });
  const off = !enabled;
  const caps = Object.entries(policy.category_caps).filter(([k]) => !k.startsWith("_"));
  const minRisk = Object.entries(policy.category_min_risk_level).filter(([k]) => !k.startsWith("_"));

  return (
    <Card>
      <CardTitle
        icon={<Landmark size={16} />}
        title="Investment policy"
        hint="House limits that keep the optimal mixes diversified."
        right={
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-3">
            <Toggle label="Apply policy" checked={enabled} onChange={onEnabled} />
            <button
              type="button"
              onClick={onReset}
              className="flex items-center gap-1.5 rounded-lg border border-line/10 px-2.5 py-1.5 text-xs text-ink-300 transition hover:border-line/25 hover:text-ink-100"
            >
              <RotateCcw size={12} /> Reset
            </button>
          </div>
        }
      />
      {off && (
        <div className="mb-4 rounded-xl border border-ci/25 bg-ci/[0.06] px-3.5 py-2.5 text-xs text-ci">
          Policy is off: the mix is pure Markowitz with only the client's risk limits, and may concentrate heavily in a few funds.
        </div>
      )}
      {errors.length > 0 && (
        <div className="mb-4 space-y-1 rounded-xl border border-bad/30 bg-bad/[0.07] px-3.5 py-2.5 text-xs text-bad">
          {errors.map((m) => (
            <div key={m}>{m}</div>
          ))}
        </div>
      )}

      <fieldset disabled={off} className={"space-y-4 " + (off ? "pointer-events-none opacity-45" : "")}>
        <Group title="Core & satellites">
          <ProductMultiSelect
            label={`Core funds (${policy.core.ids.length})`}
            value={policy.core.ids}
            products={products}
            onChange={(ids) => upd({ core: { ...policy.core, ids } })}
          />
          <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-5">
            <NumberField label="Max per core fund" kind="pct" value={policy.core.max_weight} step={1} onChange={(v) => upd({ core: { ...policy.core, max_weight: v } })} />
            <NumberField label="Min core total" kind="pct" value={policy.core.min_total} step={1} onChange={(v) => upd({ core: { ...policy.core, min_total: v } })} />
            <NumberField label="Max per satellite" kind="pct" value={policy.satellite_max_weight} step={1} onChange={(v) => upd({ satellite_max_weight: v })} />
            <NumberField label="Max all satellites" kind="pct" value={policy.satellite_total_max} step={1} onChange={(v) => upd({ satellite_total_max: v })} />
            <NumberField label="Min position" kind="pct" value={policy.min_position} step={0.5} onChange={(v) => upd({ min_position: v })} />
          </div>
          <p className="mt-2 text-[11px] text-ink-500">Satellites are every eligible fund that is not core. Positions below the minimum are dropped.</p>
        </Group>

        <Group title="Category caps">
          <div className="grid gap-6 @2xl:grid-cols-2">
            <div>
              <div className="mb-1.5 text-xs text-ink-300">Max share of the mix</div>
              <table className="w-full text-xs">
                <tbody>
                  {caps.length === 0 && (
                    <tr>
                      <td className="py-1 text-[11px] text-ink-500">None set.</td>
                    </tr>
                  )}
                  {caps.map(([cat, v]) => (
                    <tr key={cat} className="border-t border-line/[0.04]">
                      <td className="py-1 pr-2 text-ink-200">{cat}</td>
                      <td className="py-1 text-right">
                        <MiniNumber label={`${cat} cap`} kind="pct" value={v} min={0} onChange={(n) => upd({ category_caps: { ...policy.category_caps, [cat]: n } })} />
                      </td>
                      <td className="w-7 py-1 text-right">
                        <button
                          type="button"
                          aria-label={`Remove ${cat}`}
                          onClick={() => {
                            const { [cat]: _drop, ...rest } = policy.category_caps;
                            void _drop;
                            upd({ category_caps: rest });
                          }}
                          className="rounded p-1 text-ink-500 hover:text-bad"
                        >
                          <X size={12} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="mt-2 flex items-center gap-1.5">
                <Plus size={13} className="text-ink-400" />
                <AddCategory
                  placeholder="Add a cap"
                  options={categories.filter((c) => !(c in policy.category_caps))}
                  onAdd={(c) => upd({ category_caps: { ...policy.category_caps, [c]: 0.1 } })}
                />
              </div>
            </div>

            <div className="space-y-4">
              <div>
                <div className="label">Minimum risk level per category (1-5)</div>
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5 rounded-lg border border-line/[0.07] bg-ink-850 p-2">
                  {minRisk.length === 0 && <span className="text-[11px] text-ink-500">none</span>}
                  {minRisk.map(([cat, lvl]) => (
                    <span key={cat} className="inline-flex items-center gap-1 rounded-full bg-eq/10 py-0.5 pl-2 pr-1 text-[11px] text-eq ring-1 ring-inset ring-eq/25">
                      {cat}
                      <MiniNumber label={`${cat} minimum level`} kind="int" value={lvl} min={1} max={5} onChange={(n) => upd({ category_min_risk_level: { ...policy.category_min_risk_level, [cat]: n } })} />
                      <button
                        type="button"
                        aria-label={`Remove ${cat}`}
                        onClick={() => {
                          const { [cat]: _drop, ...rest } = policy.category_min_risk_level;
                          void _drop;
                          upd({ category_min_risk_level: rest });
                        }}
                        className="opacity-70 hover:opacity-100"
                      >
                        <X size={11} />
                      </button>
                    </span>
                  ))}
                  <span className="ml-auto">
                    <AddCategory
                      placeholder="+ add"
                      options={categories.filter((c) => !(c in policy.category_min_risk_level))}
                      onAdd={(c) => upd({ category_min_risk_level: { ...policy.category_min_risk_level, [c]: 3 } })}
                    />
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-ink-500">Allowed only for client risk levels at or above this (1 conservative, 5 aggressive).</p>
              </div>
              <div>
                <CategoryChips
                  label="Excluded categories"
                  value={policy.excluded_categories.list}
                  categories={categories}
                  onChange={(list) => upd({ excluded_categories: { ...policy.excluded_categories, list } })}
                />
                <p className="mt-1 text-[11px] text-ink-500">Never bought into a mix, but can still be current holdings.</p>
              </div>
            </div>
          </div>
        </Group>

        <Group title="Other rules">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <NumberField label="International share of equity, min" kind="pct" value={intl.min} step={1} onChange={(v) => upd({ international_share_of_equity: { ...intl, min: v } })} />
            <NumberField label="International share of equity, max" kind="pct" value={intl.max} step={1} onChange={(v) => upd({ international_share_of_equity: { ...intl, max: v } })} />
            <NumberField
              label="Munis only if taxable share is at least"
              kind="pct"
              value={policy.municipal_bonds_min_taxable_share.value}
              step={5}
              hint="tax-exempt only pays in a taxable account"
              onChange={(v) => upd({ municipal_bonds_min_taxable_share: { ...policy.municipal_bonds_min_taxable_share, value: v } })}
            />
          </div>
          {intl.min > intl.max && <div className="mt-2 text-[11px] text-bad">Minimum must not exceed maximum.</div>}
        </Group>
      </fieldset>
    </Card>
  );
}
