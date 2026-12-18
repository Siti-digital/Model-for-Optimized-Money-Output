import { clsx } from "clsx";
import { ChevronDown, ChevronRight, Route } from "lucide-react";
import { useState } from "react";
import { pct, usd } from "../lib/format";
import type { Trace } from "../lib/types";
import { Badge, Card, CardTitle } from "./ui";

interface Option {
  kind: string;
  label: string;
  note: string;
  allowed: boolean;
  cost?: { tax: number; irmaa: number; exit: number; spread: number; load: number };
  cost_total?: number;
  wealth?: Record<string, { median: number; p10: number }>;
  success?: number;
  benefit?: number;
  break_even_age?: number | null;
}
interface HoldingLedger {
  holding: string;
  product: string;
  account: string;
  value: number;
  verdict: string;
  chosen: string;
  reason: string;
  flip_condition: string;
  benefit: number;
  options: Option[];
}
interface PlanOption {
  key: string;
  label: string;
  ce: number;
  p10_eval: number;
  median_eval: number;
  success: number;
  cost_total: number;
}
interface Ledger {
  holdings: HoldingLedger[];
  summary: Record<string, string[]>;
  evaluation_age: number;
  hurdle: number;
  plan?: { options: PlanOption[]; best: string; gain_vs_combined: number; note: string };
}

const VERDICT: Record<string, { text: string; tone: "good" | "warn" | "bad" | "accent" | "muted" }> = {
  switch: { text: "Switch now", tone: "good" },
  partial: { text: "Partial", tone: "accent" },
  phased: { text: "Phased", tone: "accent" },
  delay: { text: "Delay", tone: "warn" },
  exchange_1035: { text: "1035 exchange", tone: "accent" },
  retain: { text: "Retain", tone: "muted" },
  not_allowed: { text: "Not allowed", tone: "bad" },
};
const ACCOUNT: Record<string, string> = { taxable: "Taxable", trad_401k: "401(k)", trad_ira: "IRA", roth: "Roth" };

/** The decision ledger: how each current holding moves to the recommended mix, with every option's cost and outcome. */
export function TransitionLedger({ trace }: { trace: Trace }) {
  const led = (trace as unknown as { transition?: Ledger | null }).transition;
  const [open, setOpen] = useState<string | null>(null);
  if (!led) return null;
  const names = Object.fromEntries(trace.inputs.products.map((p) => [p.id, p.name]));
  const ages = Object.keys(led.holdings[0]?.options.find((o) => o.wealth)?.wealth ?? {});
  const counts = Object.entries(led.summary).filter(([, v]) => v.length);

  return (
    <Card>
      <CardTitle
        icon={<Route size={16} />}
        title="How to get there: decision ledger"
        hint={`Each holding's options, simulated on the same futures; the others move now. Judged like the evaluator, by risk-adjusted spending (certainty equivalent): retain unless an option adds more than ${pct(led.hurdle, 0)} of the holding and is ahead in 95% of resamples.`}
        right={
          <span className="flex flex-wrap gap-1.5">
            {counts.map(([k, v]) => (
              <Badge key={k} tone={VERDICT[k]?.tone ?? "muted"}>
                {VERDICT[k]?.text ?? k} · {v.length}
              </Badge>
            ))}
          </span>
        }
      />
      <div className="divide-y divide-line/[0.05]">
        {led.holdings.map((h) => {
          const isOpen = open === h.holding;
          const v = VERDICT[h.verdict] ?? { text: h.verdict, tone: "muted" as const };
          return (
            <div key={h.holding} className="py-2.5">
              <button onClick={() => setOpen(isOpen ? null : h.holding)} className="flex w-full items-start gap-3 text-left">
                {isOpen ? <ChevronDown size={14} className="mt-1 text-ink-400" /> : <ChevronRight size={14} className="mt-1 text-ink-400" />}
                <div className="w-44 shrink-0">
                  <div className="num text-xs text-ink-100">
                    {h.product} <span className="text-ink-500">· {ACCOUNT[h.account] ?? h.account}</span>
                  </div>
                  <div className="truncate text-[11px] text-ink-500">{names[h.product]}</div>
                  <div className="num text-[11px] text-ink-400">{usd(h.value)}</div>
                </div>
                <div className="w-28 shrink-0 pt-0.5">
                  <Badge tone={v.tone}>{v.text}</Badge>
                </div>
                <div className="min-w-0 flex-1 text-xs leading-relaxed text-ink-300">
                  {h.reason}
                  <div className="mt-0.5 text-[11px] text-ink-500">Flips if: {h.flip_condition.replace(/^Flips to /, "→ ")}</div>
                </div>
              </button>
              {isOpen && (
                <div className="mt-2 overflow-x-auto pl-7">
                  <table className="w-full text-[11px]">
                    <thead>
                      <tr className="border-b border-line/[0.06] text-left text-ink-500">
                        <th className="py-1.5 pr-3 font-medium">Option</th>
                        <th className="py-1.5 pr-3 text-right font-medium">Cost</th>
                        {ages.map((a) => (
                          <th key={a} className="py-1.5 pr-3 text-right font-medium">
                            At {a} (median / p10)
                          </th>
                        ))}
                        <th className="py-1.5 pr-3 text-right font-medium">Success</th>
                        <th className="py-1.5 pr-3 text-right font-medium" title="Risk-adjusted (certainty-equivalent) spending per year, compared with keeping the holding">
                          vs retain, per year
                        </th>
                        <th className="py-1.5 text-right font-medium">Ahead from</th>
                      </tr>
                    </thead>
                    <tbody>
                      {h.options.map((o) => (
                        <tr key={o.kind} className={clsx("border-b border-line/[0.03]", o.kind === h.chosen && "bg-best/5")}>
                          <td className="py-1.5 pr-3">
                            <div className={clsx(o.kind === h.chosen ? "text-best" : "text-ink-200")}>{o.label}</div>
                            {o.note && <div className="text-ink-500">{o.note}</div>}
                          </td>
                          {o.allowed ? (
                            <>
                              <td
                                className="num py-1.5 pr-3 text-right text-ink-200"
                                title={o.cost ? `tax ${usd(o.cost.tax)} · IRMAA ${usd(o.cost.irmaa)} · ACA ${usd((o.cost as { aca?: number }).aca ?? 0)} · exit ${usd(o.cost.exit)} · spread ${usd(o.cost.spread)} · load ${usd(o.cost.load)}` : undefined}
                              >
                                {usd(o.cost_total ?? 0)}
                              </td>
                              {ages.map((a) => (
                                <td key={a} className="num py-1.5 pr-3 text-right text-ink-300">
                                  {usd(o.wealth?.[a]?.median ?? 0)}
                                  <span className="text-ink-500"> / {usd(o.wealth?.[a]?.p10 ?? 0)}</span>
                                </td>
                              ))}
                              <td className="num py-1.5 pr-3 text-right text-ink-300">{pct(o.success ?? 0, 1)}</td>
                              <td className={clsx("num py-1.5 pr-3 text-right", (o.benefit ?? 0) >= 0 ? "text-best" : "text-bad")}>
                                {(o.benefit ?? 0) >= 0 ? "+" : "−"}
                                {usd(Math.abs(o.benefit ?? 0))}
                              </td>
                              <td className="num py-1.5 text-right text-ink-400">{o.break_even_age ?? "–"}</td>
                            </>
                          ) : (
                            <td colSpan={ages.length + 4} className="py-1.5 text-bad">
                              not allowed
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          );
        })}
      </div>
      {led.plan && led.plan.options.length > 0 && (
        <div className="mt-4 rounded-xl border border-line/[0.05] bg-ink-850/60 p-4">
          <div className="label mb-2">The whole portfolio</div>
          <p className="mb-2 text-xs leading-relaxed text-ink-400">{led.plan.note}</p>
          <div className="overflow-x-auto">
            <table className="num w-full text-[11px]">
              <thead>
                <tr className="border-b border-line/[0.06] text-left text-ink-500">
                  <th className="py-1.5 pr-3 font-medium">Plan</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Cost</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Risk-adjusted spending / yr</th>
                  <th className="py-1.5 pr-3 text-right font-medium">At {led.evaluation_age} (median / p10)</th>
                  <th className="py-1.5 text-right font-medium">Success</th>
                </tr>
              </thead>
              <tbody>
                {led.plan.options.map((o) => (
                  <tr key={o.key} className={clsx("border-b border-line/[0.03]", o.key === led.plan!.best && "bg-best/5")}>
                    <td className={clsx("py-1.5 pr-3", o.key === led.plan!.best ? "text-best" : "text-ink-200")}>
                      {o.label}
                      {o.key === led.plan!.best && " (chosen)"}
                    </td>
                    <td className="py-1.5 pr-3 text-right text-ink-200">{usd(o.cost_total)}</td>
                    <td className="py-1.5 pr-3 text-right text-ink-200">{usd(o.ce)}</td>
                    <td className="py-1.5 pr-3 text-right text-ink-300">
                      {usd(o.median_eval)} <span className="text-ink-500">/ {usd(o.p10_eval)}</span>
                    </td>
                    <td className="py-1.5 text-right text-ink-300">{pct(o.success, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Card>
  );
}
