import { Briefcase, Plus, Trash2 } from "lucide-react";
import { ACCOUNT_COLOR } from "../lib/colors";
import { pct, usd } from "../lib/format";
import { ACCOUNT_LABEL, type AccountId, type Holding, type Product } from "../lib/types";
import { ProductPicker } from "./ProductCatalogue";
import { StepDot } from "./RiskCard";
import { Card, CardTitle, NumberField } from "./ui";

const ACCOUNTS = Object.keys(ACCOUNT_LABEL) as AccountId[];

export function HoldingsCard({
  holdings,
  products,
  step,
  onChange,
}: {
  holdings: Holding[];
  products: Product[];
  step: number;
  onChange: (h: Holding[]) => void;
}) {
  const total = holdings.reduce((s, h) => s + h.value, 0);
  const sum = (a: AccountId) => holdings.filter((h) => h.account === a).reduce((s, h) => s + h.value, 0);
  const patch = (idx: number, p: Partial<Holding>) => onChange(holdings.map((h, i) => (i === idx ? { ...h, ...p } : h)));

  return (
    <Card>
      <CardTitle
        icon={step ? <StepDot n={step} /> : <Briefcase size={16} />}
        title="Current holdings"
        hint="What the client owns today. Sales inside 401(k), IRA and Roth are tax-free; in the taxable account the cost basis sets the tax."
        right={
          <div className="text-right">
            <div className="label">Total</div>
            <div className="num text-sm font-semibold text-ink-100">{usd(total)}</div>
          </div>
        }
      />
      <div className="flex h-2 w-full overflow-hidden rounded-full bg-ink-700">
        {ACCOUNTS.map((a) => (
          <div key={a} className="h-full transition-all duration-500" style={{ width: `${total ? (sum(a) / total) * 100 : 0}%`, background: ACCOUNT_COLOR[a] }} />
        ))}
      </div>

      <div className="mt-4 space-y-3">
        {ACCOUNTS.map((a) => {
          const rows = holdings.map((h, i) => ({ h, i })).filter((x) => x.h.account === a);
          const v = sum(a);
          return (
            <section key={a} className="rounded-xl border border-line/[0.06] bg-ink-850/40 p-3.5">
              <div className="mb-2.5 flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-sm font-medium text-ink-100">
                  <span className="h-2.5 w-2.5 rounded-sm" style={{ background: ACCOUNT_COLOR[a] }} />
                  {ACCOUNT_LABEL[a]}
                </span>
                <span className="num text-xs text-ink-200">
                  {usd(v)} <span className="text-ink-500">· {pct(total ? v / total : 0)}</span>
                </span>
              </div>
              {rows.length === 0 && <div className="py-1 text-[11px] text-ink-500">Nothing held here.</div>}
              <div className="space-y-2">
                {rows.map(({ h, i }) => {
                  const taxable = a === "taxable";
                  const gain = h.value - h.cost_basis;
                  return (
                    <div
                      key={i}
                      className={
                        "grid items-end gap-2.5 rounded-lg border border-line/[0.04] p-2.5 " +
                        (taxable ? "grid-cols-2 sm:grid-cols-[minmax(0,1fr)_140px_140px_auto]" : "grid-cols-2 sm:grid-cols-[minmax(0,1fr)_140px_auto]")
                      }
                    >
                      <div className="col-span-2 sm:col-span-1">
                        <ProductPicker label="Product" value={h.product_id} products={products} onChange={(id) => patch(i, { product_id: id })} />
                      </div>
                      <NumberField
                        label="Value"
                        kind="usd"
                        value={h.value}
                        onChange={(x) => patch(i, taxable ? { value: x } : { value: x, cost_basis: x })}
                      />
                      {taxable && (
                        <NumberField
                          label="Cost basis"
                          kind="usd"
                          value={h.cost_basis}
                          onChange={(x) => patch(i, { cost_basis: x })}
                          hint={`${gain >= 0 ? "+" : ""}${usd(gain)} gain`}
                        />
                      )}
                      <button
                        type="button"
                        onClick={() => onChange(holdings.filter((_, j) => j !== i))}
                        disabled={holdings.length <= 1}
                        title="Remove holding"
                        className="mb-1 justify-self-end rounded-lg p-2 text-ink-500 transition hover:bg-bad/10 hover:text-bad disabled:opacity-30"
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  );
                })}
              </div>
              <button
                type="button"
                onClick={() => onChange([...holdings, { product_id: products[0]?.id ?? "", value: 10000, cost_basis: 10000, account: a }])}
                className="mt-2.5 flex items-center gap-1.5 rounded-lg border border-dashed border-line/15 px-3 py-1.5 text-xs text-ink-300 transition hover:border-eq/50 hover:text-eq"
              >
                <Plus size={13} /> Add holding to {ACCOUNT_LABEL[a]}
              </button>
            </section>
          );
        })}
      </div>
    </Card>
  );
}
