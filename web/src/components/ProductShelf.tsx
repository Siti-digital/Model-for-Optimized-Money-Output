import { Pager, usePaged } from "./Pager";
import { ArrowDown, ArrowUp, Package, Search, X } from "lucide-react";
import { memo, useMemo, useState } from "react";
import { productColor } from "../lib/colors";
import { pct } from "../lib/format";
import { TAX_CLASS_LABEL, type Product, type TaxClass } from "../lib/types";
import { catOf, describeAssumptions, FILTERS, groupByCategory, matches, methodBadge } from "./ProductCatalogue";
import { SourcesBlock } from "./SourceTable";
import { AskCopilot } from "./AskCopilot";
import { Badge, Card, CardTitle, Chip, NumberField, SelectField, Toggle } from "./ui";

type SortKey = "name" | "expected_return" | "volatility" | "expense_ratio";
const ALL = "__all";
const HELD = "__held";

// The vehicle column only shows when the shelf has room (container width), so product names never get cut short.
const COLS =
  "grid-cols-[minmax(0,1fr)_64px_64px_60px] sm:grid-cols-[minmax(0,1.9fr)_64px_64px_60px_minmax(0,1fr)] @5xl:grid-cols-[minmax(0,1.7fr)_minmax(0,0.9fr)_64px_64px_60px_minmax(0,1.1fr)]";

export function ProductShelf({
  products,
  order,
  heldIds,
  coreIds,
  onEdit,
  changedIds,
  hasRun = false,
  title = "Product shelf",
  hint,
}: {
  products: Product[];
  order: string[];
  heldIds: Set<string>;
  coreIds: Set<string>;
  /** edits the client's copy of a product (left out: the shelf is read-only) */
  onEdit?: (id: string, patch: Partial<Product>) => void;
  /** products this client has changed from the firm's catalogue */
  changedIds?: Set<string>;
  /** the client has an analysis to test additions and removals against */
  hasRun?: boolean;
  title?: string;
  hint?: string;
}) {
  const [cat, setCat] = useState(ALL);
  const [q, setQ] = useState("");
  const [methods, setMethods] = useState<Set<string>>(new Set());
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 } | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);

  const cats = useMemo(() => groupByCategory(products).map(([c, l]) => [c, l.length] as const), [products]);
  const heldCount = useMemo(() => products.filter((p) => heldIds.has(p.id)).length, [products, heldIds]);

  const visible = useMemo(() => {
    const s = q.trim();
    const rows = products.filter(
      (p) =>
        (cat === ALL || (cat === HELD ? heldIds.has(p.id) : catOf(p) === cat)) &&
        matches(p, s) &&
        (methods.size === 0 || (p.assumptions && methods.has(p.assumptions.method))),
    );
    if (sort) {
      const { key, dir } = sort;
      rows.sort((a, b) => (key === "name" ? a.name.localeCompare(b.name) : (a[key] as number) - (b[key] as number)) * dir);
    } else if (cat === ALL) {
      const rank = new Map(groupByCategory(rows).flatMap(([, l], gi) => l.map((p) => [p.id, gi] as const)));
      rows.sort((a, b) => (rank.get(a.id) ?? 0) - (rank.get(b.id) ?? 0));
    }
    return rows;
  }, [products, cat, q, methods, sort, heldIds]);

  const paged = usePaged(visible, { size: 25, id: "products", sizes: [25, 50, 100], reset: `${cat}|${q}|${[...methods].join(",")}|${sort?.key}|${sort?.dir}` });
  const open = openId ? products.find((p) => p.id === openId) ?? null : null;
  const clickSort = (key: SortKey) =>
    setSort((s) => (s?.key !== key ? { key, dir: key === "name" ? 1 : -1 } : s.dir === -1 && key !== "name" ? { key, dir: 1 } : s.dir === 1 && key === "name" ? { key, dir: -1 } : null));
  const toggleMethod = (m: string) =>
    setMethods((s) => {
      const n = new Set(s);
      if (n.has(m)) n.delete(m);
      else n.add(m);
      return n;
    });

  return (
    <Card>
      <CardTitle
        icon={<Package size={16} />}
        title={title}
        hint={hint ?? `${products.length} products in ${cats.length} categories. Click a product for its sources${onEdit ? " and to edit its numbers" : ""}.`}
      />
      <div className="grid gap-4 @2xl:grid-cols-[200px_minmax(0,1fr)]">
        <nav className="flex gap-1 overflow-x-auto pb-1 @2xl:max-h-[600px] @2xl:flex-col @2xl:overflow-y-auto @2xl:pb-0">
          <CatButton on={cat === ALL} onClick={() => setCat(ALL)} label="All" n={products.length} />
          {heldIds.size > 0 && <CatButton on={cat === HELD} onClick={() => setCat(HELD)} label="Held by this client" n={heldCount} accent />}
          <div className="my-1 hidden border-t border-line/[0.05] @2xl:block" />
          {cats.map(([c, n]) => (
            <CatButton key={c} on={cat === c} onClick={() => setCat(c)} label={c} n={n} />
          ))}
        </nav>

        <div className="min-w-0">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <div className="flex min-w-[200px] flex-1 items-center gap-2 rounded-lg border border-line/[0.07] bg-ink-850 px-3 focus-within:border-eq/60">
              <Search size={14} className="text-ink-400" />
              <input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Search id, name or ticker"
                className="w-full bg-transparent py-2 text-sm text-ink-100 outline-none placeholder:text-ink-500"
              />
            </div>
            {FILTERS.map((f) => (
              <Chip key={f.key} on={methods.has(f.key)} onClick={() => toggleMethod(f.key)}>
                {f.label}
              </Chip>
            ))}
          </div>

          <div className={"grid gap-4 " + (open ? "@4xl:grid-cols-[minmax(0,1fr)_380px]" : "")}>
            <div className="min-w-0 overflow-hidden rounded-xl border border-line/[0.06]">
              <div className={`grid ${COLS} gap-x-3 border-b border-line/[0.06] bg-ink-850/80 px-3 py-2 text-[11px] font-semibold text-ink-400`}>
                <SortHead k="name" label="Product" sort={sort} onSort={clickSort} />
                <span className="hidden @5xl:block">Vehicle</span>
                <SortHead k="expected_return" label="Return" sort={sort} onSort={clickSort} right />
                <SortHead k="volatility" label="Vol." sort={sort} onSort={clickSort} right />
                <SortHead k="expense_ratio" label="Fee" sort={sort} onSort={clickSort} right />
                <span className="hidden text-right sm:block">Source · flags</span>
              </div>
              <div className="divide-y divide-line/[0.04]">
                {visible.length === 0 && <p className="py-8 text-center text-sm text-ink-500">No products match.</p>}
                {(paged.pageItems ?? []).map((p) => (
                  <Row
                    key={p.id}
                    p={p}
                    color={productColor(order, p.id)}
                    held={heldIds.has(p.id)}
                    core={coreIds.has(p.id)}
                    active={p.id === openId}
                    onOpen={setOpenId}
                  />
                ))}
              </div>
            </div>
            {open && (
              <Detail
                key={open.id}
                p={open}
                held={heldIds.has(open.id)}
                changed={!!changedIds?.has(open.id)}
                hasRun={hasRun}
                onEdit={onEdit ? (patch) => onEdit(open.id, patch) : undefined}
                onClose={() => setOpenId(null)}
              />
            )}
          </div>
          {paged.total > paged.pageSize ? (
            <Pager page={paged.page} pageSize={paged.pageSize} total={paged.total} onPage={paged.setPage} onPageSize={paged.setPageSize} sizes={[25, 50, 100]} noun="products" />
          ) : (
            <div className="mt-2 text-[11px] text-ink-500">
              {visible.length} of {products.length} shown
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

function CatButton({ on, onClick, label, n, accent }: { on: boolean; onClick: () => void; label: string; n: number; accent?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={
        "flex shrink-0 items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition " +
        (on ? "bg-eq/15 text-ink-100 ring-1 ring-inset ring-eq/35" : "text-ink-300 hover:bg-line/[0.04] hover:text-ink-100")
      }
    >
      <span className={accent && !on ? "text-eq" : ""}>{label}</span>
      <span className="num text-[11px] text-ink-400">{n}</span>
    </button>
  );
}

function SortHead({
  k,
  label,
  sort,
  onSort,
  right,
}: {
  k: SortKey;
  label: string;
  sort: { key: SortKey; dir: 1 | -1 } | null;
  onSort: (k: SortKey) => void;
  right?: boolean;
}) {
  const on = sort?.key === k;
  return (
    <button
      type="button"
      onClick={() => onSort(k)}
      className={"flex items-center gap-0.5 hover:text-ink-100 " + (right ? "justify-end" : "") + (on ? " text-eq" : "")}
    >
      {label}
      {on && (sort!.dir === 1 ? <ArrowUp size={10} /> : <ArrowDown size={10} />)}
    </button>
  );
}

const Row = memo(function Row({
  p,
  color,
  held,
  core,
  active,
  onOpen,
}: {
  p: Product;
  color: string;
  held: boolean;
  core: boolean;
  active: boolean;
  onOpen: (id: string) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onOpen(p.id)}
      className={`grid w-full ${COLS} items-center gap-x-3 px-3 py-2 text-left transition ${active ? "bg-eq/[0.08]" : "hover:bg-line/[0.03]"}`}
    >
      <span className="min-w-0">
        <span className="flex items-center gap-2">
          <span className="rounded-md px-1.5 py-0.5 text-[11px] font-semibold" style={{ background: `${color}22`, color }}>
            {p.id}
          </span>
          <span className="truncate text-[13px] text-ink-100">{p.name}</span>
        </span>
        {p.representative_fund && <span className="num mt-0.5 block truncate text-[11px] text-ink-500">{p.representative_fund}</span>}
      </span>
      <span className="hidden truncate text-[11px] text-ink-400 @5xl:block">{p.vehicle ?? ""}</span>
      <span className="num text-right text-xs text-ink-100">{pct(p.expected_return, 1)}</span>
      <span className="num text-right text-xs text-ink-300">{pct(p.volatility, 1)}</span>
      <span className="num text-right text-xs text-ink-400">{pct(p.expense_ratio, 2)}</span>
      <span className="hidden flex-wrap justify-end gap-1 sm:flex">
        {methodBadge(p)}
        {held && <Badge tone="accent">held</Badge>}
        {core && <Badge tone="good">core</Badge>}
        {p.open_to_new_money === false && <Badge tone="warn">closed</Badge>}
        {p.surrender_schedule && p.surrender_schedule.length > 0 && <Badge tone="muted">surrender</Badge>}
      </span>
    </button>
  );
});

function Detail({
  p,
  onEdit,
  onClose,
  held,
  changed,
  hasRun,
}: {
  p: Product;
  onEdit?: (patch: Partial<Product>) => void;
  onClose: () => void;
  held: boolean;
  changed: boolean;
  hasRun: boolean;
}) {
  const lines = describeAssumptions(p);
  const taxOptions = Object.entries(TAX_CLASS_LABEL).map(([value, label]) => ({ value: value as TaxClass, label }));
  return (
    <aside className="min-w-0 self-start rounded-xl border border-line/[0.08] bg-ink-900/60 p-4 @4xl:sticky @4xl:top-4">
      <div className="mb-3 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-ink-100">
            {p.id} · {p.name}
          </div>
          <div className="mt-0.5 text-[11px] text-ink-400">
            {[p.representative_fund, p.vehicle, p.asset_class, catOf(p)].filter(Boolean).join(" · ")}
          </div>
        </div>
        <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-ink-400 hover:bg-line/5 hover:text-ink-100">
          <X size={15} />
        </button>
      </div>

      {changed && <p className="mb-3 rounded-lg bg-ci/10 px-2.5 py-1.5 text-[12px] text-ci">Changed for this client: their analyses use these numbers, not the firm's.</p>}
      {onEdit ? (
        <div className="grid grid-cols-2 gap-3">
          <NumberField label="Expected return" kind="pct" value={p.expected_return} onChange={(v) => onEdit({ expected_return: v })} />
          <NumberField label="Volatility" kind="pct" value={p.volatility} onChange={(v) => onEdit({ volatility: v })} />
          <NumberField label="Annual fee" kind="pct" value={p.expense_ratio} onChange={(v) => onEdit({ expense_ratio: v })} />
          <NumberField label="Exit charge" kind="pct" value={p.exit_charge} onChange={(v) => onEdit({ exit_charge: v })} />
          <SelectField label="Tax class" value={p.tax_class ?? "equity"} options={taxOptions} onChange={(v) => onEdit({ tax_class: v })} />
          <div className="flex items-end pb-2">
            <Toggle label="Open to new money" checked={p.open_to_new_money !== false} onChange={(v) => onEdit({ open_to_new_money: v })} />
          </div>
        </div>
      ) : (
        <div className="num grid grid-cols-3 gap-2 text-[12.5px] text-ink-300">
          <span>Return {pct(p.expected_return, 1)}</span>
          <span>Vol. {pct(p.volatility, 1)}</span>
          <span>Fee {pct(p.expense_ratio, 2)}</span>
        </div>
      )}
      {hasRun && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          <AskCopilot prompt={`What happens if I move 10% of the proposed portfolio into ${p.id}?`} edit>
            Test adding {p.id}
          </AskCopilot>
          {held && <AskCopilot prompt={`What if the client keeps today's ${p.id} instead of selling it?`}>Test keeping {p.id}</AskCopilot>}
          <AskCopilot prompt={`What happens if ${p.id} is removed from the proposed portfolio?`}>Test removing {p.id}</AskCopilot>
        </div>
      )}

      <div className="mt-4 space-y-3 border-t border-line/[0.05] pt-3">
        <div>
          <div className="label">Where the numbers come from</div>
          <ul className="mt-1.5 space-y-1 text-[12px] leading-relaxed text-ink-300">
            {lines.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
          {p.assumptions?.url && (
            <a href={p.assumptions.url} target="_blank" rel="noreferrer" className="mt-1 inline-block text-[11px] text-eq hover:underline">
              Source document
            </a>
          )}
        </div>
        {p.source && (
          <div>
            <div className="label">Source</div>
            <p className="mt-1.5 break-words text-[12px] leading-relaxed text-ink-400">{p.source}</p>
          </div>
        )}
        <SourcesBlock p={p as unknown as Parameters<typeof SourcesBlock>[0]["p"]} />
        {p.surrender_schedule && p.surrender_schedule.length > 0 && (
          <div>
            <div className="label">Surrender schedule</div>
            <p className="num mt-1.5 text-[12px] text-ink-300">{p.surrender_schedule.map((x, i) => `yr ${i + 1}: ${pct(x, 1)}`).join(" · ")}</p>
          </div>
        )}
        {p.guarantee && (
          <div>
            <div className="label">Guarantee</div>
            <p className="num mt-1.5 text-[12px] text-ink-300">
              {Object.entries(p.guarantee)
                .map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "number" && v < 1 && k !== "years" ? pct(v, 2) : String(v)}`)
                .join(" · ")}
            </p>
          </div>
        )}
      </div>
    </aside>
  );
}
