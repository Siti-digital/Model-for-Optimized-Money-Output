import { clsx } from "clsx";
import { Info, Lock, Wallet } from "lucide-react";
import { useMemo, useState } from "react";
import { productColor } from "../lib/colors";
import { pct, usd } from "../lib/format";
import type { LocAccount, LocationResult, OptimizerExtras } from "../lib/locationTypes";
import type { Trace } from "../lib/types";
import { Badge, Card, CardTitle } from "./ui";

const ACCOUNTS: { id: LocAccount; label: string }[] = [
  { id: "taxable", label: "Taxable" },
  { id: "trad_401k", label: "401(k)" },
  { id: "trad_ira", label: "Trad. IRA" },
  { id: "roth", label: "Roth" },
];

const TAG_TONE: Record<string, "good" | "warn" | "bad" | "accent" | "muted"> = {
  efficient: "good",
  neutral: "warn",
  inefficient: "bad",
  tax_exempt: "accent",
  deferred: "muted",
};

const RULE = [
  "Locked holdings stay put",
  "Munis → taxable",
  "Tax-inefficient → 401(k)/IRA",
  "Highest growth → Roth",
  "Most tax-efficient → taxable",
  "Rest → 401(k)/IRA",
];

/** Asset location: how each candidate's household mix is placed across the client's accounts. */
export function LocationCard({ trace, defaultMixId }: { trace: Trace; defaultMixId?: string }) {
  const opt = trace.optimizer as unknown as OptimizerExtras;
  const loc = opt.location ?? {};
  const options = useMemo(
    () =>
      (opt.candidates_table ?? [])
        .filter((r) => loc[r.id])
        .map((r) => ({ id: r.id, label: `${r.id} · ${r.label ?? r.type}` })),
    [opt.candidates_table, loc],
  );
  const recommended = opt.mixes.find((m) => m.id === defaultMixId)?.candidate_id;
  const [pick, setPick] = useState<string | undefined>(undefined);
  const cid = pick ?? (recommended && loc[recommended] ? recommended : options[0]?.id);
  const r: LocationResult | undefined = cid ? loc[cid] : undefined;
  const order = trace.meta.product_order;
  const products = useMemo(() => Object.fromEntries(trace.inputs.products.map((p) => [p.id, p])), [trace.inputs.products]);

  if (!r || options.length === 0) return null;
  const rows = Object.keys(r.target).sort((a, b) => (r.target[b] ?? 0) - (r.target[a] ?? 0));
  const cell = (a: LocAccount, k: string) => r.accounts[a].holdings[k] ?? 0;
  const lockedRows = ACCOUNTS.flatMap((a) => Object.entries(r.accounts[a.id].locked).map(([k, v]) => ({ k, v, a: a.id })));

  return (
    <Card>
      <CardTitle
        icon={<Wallet size={16} />}
        title="Asset location"
        hint="Which account each fund goes in. Household weights stay equal to the mix; only the placement changes."
        right={
          <select
            value={cid}
            onChange={(e) => setPick(e.target.value)}
            className="num rounded-lg border border-line/10 bg-ink-900 px-2 py-1.5 text-xs text-ink-200 outline-none"
          >
            {options.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
                {o.id === recommended ? " (recommended)" : ""}
              </option>
            ))}
          </select>
        }
      />

      <div className="mb-3 flex flex-wrap items-center gap-1.5 text-[11px] text-ink-400">
        {RULE.map((s, i) => (
          <span key={s} className="rounded-md border border-line/[0.06] bg-ink-850 px-2 py-0.5">
            <span className="num mr-1 text-ink-500">{i}</span>
            {s}
          </span>
        ))}
        <span className="ml-auto">
          {r.within_tolerance ? (
            <Badge tone="good">household = target (±{pct(0.005, 1)}) · max gap {pct(r.max_deviation, 2)}</Badge>
          ) : (
            <Badge tone="bad">household off target by {pct(r.max_deviation, 2)}</Badge>
          )}
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-line/[0.06] text-left text-[11px] text-ink-500">
              <th className="py-2 pr-3 font-medium">Fund</th>
              <th className="py-2 pr-3 font-medium">Tax efficiency</th>
              {ACCOUNTS.map((a) => (
                <th key={a.id} className="py-2 pr-3 text-right font-medium">
                  {a.label}
                </th>
              ))}
              <th className="py-2 pr-3 text-right font-medium">Household</th>
              <th className="py-2 text-right font-medium">Target</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((k) => {
              const t = r.tags[k];
              return (
                <tr key={k} className="border-b border-line/[0.04]">
                  <td className="py-1.5 pr-3">
                    <span className="flex items-center gap-2">
                      <span className="h-2 w-2 rounded-full" style={{ background: productColor(order, k) }} />
                      <span className="num text-ink-100">{k}</span>
                      <span className="truncate text-ink-500">{products[k]?.name}</span>
                    </span>
                  </td>
                  <td className="py-1.5 pr-3" title={t ? `${t.why} · est. yearly tax drag ${pct(t.drag, 2)}` : undefined}>
                    {t && <Badge tone={TAG_TONE[t.tag] ?? "muted"}>{t.tag.replace("_", " ")}</Badge>}
                  </td>
                  {ACCOUNTS.map((a) => {
                    const v = cell(a.id, k);
                    return (
                      <td key={a.id} className={clsx("num py-1.5 pr-3 text-right", v > 0 ? "text-ink-100" : "text-ink-600")}>
                        {v > 0 ? usd(v) : "–"}
                      </td>
                    );
                  })}
                  <td className="num py-1.5 pr-3 text-right text-ink-200">{pct(r.household[k] ?? 0, 1)}</td>
                  <td className="num py-1.5 text-right text-ink-400">{pct(r.target[k] ?? 0, 1)}</td>
                </tr>
              );
            })}
            {lockedRows.map(({ k, v, a }) => (
              <tr key={`locked-${a}-${k}`} className="border-b border-line/[0.04] text-ink-400">
                <td className="py-1.5 pr-3">
                  <span className="flex items-center gap-2">
                    <Lock size={11} />
                    <span className="num">{k}</span>
                    <span className="truncate text-ink-500">{products[k]?.name}</span>
                  </span>
                </td>
                <td className="py-1.5 pr-3">
                  <Badge tone="muted">locked</Badge>
                </td>
                {ACCOUNTS.map((acc) => (
                  <td key={acc.id} className="num py-1.5 pr-3 text-right">
                    {acc.id === a ? usd(v) : "–"}
                  </td>
                ))}
                <td className="py-1.5 pr-3 text-right">–</td>
                <td className="py-1.5 text-right">–</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="text-ink-300">
              <td className="pt-2 pr-3 font-medium" colSpan={2}>
                Account total
              </td>
              {ACCOUNTS.map((a) => (
                <td key={a.id} className="num pt-2 pr-3 text-right">
                  {usd(r.accounts[a.id].balance)}
                </td>
              ))}
              <td className="num pt-2 pr-3 text-right">{usd(r.movable_total + r.locked_total)}</td>
              <td />
            </tr>
          </tfoot>
        </table>
      </div>

      {(r.notes.length > 0 || r.muni_test.present) && (
        <div className="mt-3 space-y-1 text-[11px] text-ink-400">
          {r.muni_test.present && r.muni_test.funds?.map((f) => (
            <p key={f.id} className="flex items-start gap-1.5">
              <Info size={12} className="mt-px shrink-0" />
              {f.id}: tax-equivalent return {pct(f.tax_equivalent, 2)} at the client's {pct(r.muni_test.federal_bracket ?? 0, 0)} federal
              bracket vs {pct(f.taxable_bond, 2)} for {r.muni_test.reference_bond} — munis {f.better ? "pay" : "do not pay"} here.
            </p>
          ))}
          {r.notes.map((n) => (
            <p key={n} className="flex items-start gap-1.5 text-amber-300/80">
              <Info size={12} className="mt-px shrink-0" />
              {n}
            </p>
          ))}
        </div>
      )}
      <p className="mt-2 text-[11px] text-ink-500">
        The simulation still holds each mix in every account in the same proportions; this placement is the recommended
        implementation.
      </p>
    </Card>
  );
}
