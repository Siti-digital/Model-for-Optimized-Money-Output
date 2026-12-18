import { CalendarClock, Gauge, Landmark, ListChecks, Radar, ScrollText } from "lucide-react";
import { pct, usd } from "../lib/format";
import type { Trace } from "../lib/types";
import { planName, tidyText } from "../lib/plan";
import { Badge, Card, CardTitle } from "./ui";

/* Step 8: the recommendation as something to act on and file (src/recommendation.py). Each block is its own card so
   the Recommendation page can place them on separate tabs. */

interface CalRow {
  age: number;
  year: number;
  items: { kind: string; text: string }[];
}
interface Alt {
  id: string;
  role: string;
  label: string;
  type: string;
  ce: number | null;
  p10: number | null;
  success: number;
  switching_cost: number;
  fee_rate: number;
  why_not: string;
}
interface Step8 {
  as_of?: string;
  calendar?: CalRow[];
  alternatives?: Alt[];
  sensitivity?: string[];
  monitoring?: string[];
  disclosures?: string[];
  client_report_html?: string;
  step8_error?: string;
}

interface BalanceSheet {
  error?: string;
  rate: number;
  text: string;
  assets: { portfolio: number; future_saving: number; social_security: number; pension: number };
  assets_total: number;
  liabilities: number;
  funded_ratio: number;
  funded_ratio_expected: number;
  guaranteed_coverage: number;
}

const KIND_TONE: Record<string, "good" | "warn" | "accent" | "muted"> = {
  trade: "accent",
  hold: "muted",
  ss: "good",
  pension: "warn",
  roth: "good",
  rmd: "muted",
  medicare: "muted",
  irmaa: "warn",
  health: "warn",
  glide: "accent",
  retire: "good",
  save: "muted",
  monitor: "muted",
};

const step8 = (trace: Trace) => trace.recommendation as unknown as Step8;

export const hasClientReport = (trace: Trace) => !!step8(trace).client_report_html;

/** Download the printable client report (HTML produced by the engine). */
export function downloadClientReport(trace: Trace) {
  const s = step8(trace);
  if (!s.client_report_html) return;
  const persona = trace.inputs.persona;
  const blob = new Blob([s.client_report_html], { type: "text/html" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `recommendation-${persona.name.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}.html`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Open the client report in a new tab (to read or print). */
export function openClientReport(trace: Trace) {
  const s = step8(trace);
  if (!s.client_report_html) return;
  const url = URL.createObjectURL(new Blob([s.client_report_html], { type: "text/html" }));
  const w = window.open(url, "_blank", "noopener");
  if (!w) downloadClientReport(trace);
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function BalanceSheetCard({ trace, compact = false }: { trace: Trace; compact?: boolean }) {
  const persona = trace.inputs.persona;
  const bs = (trace.inputs as unknown as { balance_sheet?: BalanceSheet }).balance_sheet;
  if (!bs || bs.error) return null;
  const rows: [string, number][] = [
    ["Investments", bs.assets.portfolio],
    ["Future saving", bs.assets.future_saving],
    ["Social Security", bs.assets.social_security],
    ["Pension", bs.assets.pension],
    ["Total assets", bs.assets_total],
    ["Spending to " + persona.horizon_age, bs.liabilities],
  ];
  return (
    <Card>
      <CardTitle
        icon={<Landmark size={16} />}
        title="Household balance sheet"
        hint={compact ? "From the last run, in today's dollars." : `Present values in today's dollars at the ${pct(bs.rate, 2)} real TIPS yield, before income tax. Planning to ${persona.horizon_age}, and weighted by life expectancy.`}
        right={<Badge tone={bs.funded_ratio >= 1 ? "good" : "bad"}>funded {bs.funded_ratio.toFixed(2)}×</Badge>}
      />
      {!compact && <p className="mb-3 text-[13px] leading-relaxed text-ink-300">{bs.text}</p>}
      <div className={compact ? "grid grid-cols-2 gap-2 text-xs" : "grid grid-cols-2 gap-2 text-xs @xl:grid-cols-3 @5xl:grid-cols-6"}>
        {rows.map(([k, v]) => (
          <div key={k} className="rounded-lg border border-line/[0.06] bg-ink-850 px-3 py-2">
            <div className="text-[11px] font-medium text-ink-400">{k}</div>
            <div className="num text-[13px] text-ink-100">{usd(v)}</div>
          </div>
        ))}
      </div>
      <p className="mt-2.5 text-xs leading-relaxed text-ink-400">
        Weighted by life expectancy: funded {bs.funded_ratio_expected.toFixed(2)}×. Guaranteed income covers {pct(bs.guaranteed_coverage, 0)} of spending at 70.
      </p>
    </Card>
  );
}

export function CalendarCard({ trace, actions }: { trace: Trace; actions?: React.ReactNode }) {
  const s = step8(trace);
  if (!s.calendar) return null;
  return (
    <Card>
      <CardTitle
        icon={<CalendarClock size={16} />}
        title="What to do, and when"
        hint="Every action in the recommendation, by year: trades from the decision ledger, claiming, the pension election, conversions, Medicare and RMDs."
        right={actions}
      />
      <div className="max-h-[560px] divide-y divide-line/[0.06] overflow-y-auto pr-1">
        {s.calendar.map((r) => (
          <div key={r.age} className="grid grid-cols-[76px_1fr] gap-3 py-2.5 text-[13px]">
            <div className="num text-xs text-ink-400">
              <div className="text-[13px] font-medium text-ink-100">{r.year}</div>age {r.age}
            </div>
            <ul className="space-y-1.5">
              {r.items.map((i) => (
                <li key={i.text} className="flex items-start gap-2 leading-relaxed text-ink-300">
                  <Badge tone={KIND_TONE[i.kind] ?? "muted"} className="mt-px w-[68px] justify-center">
                    {i.kind}
                  </Badge>
                  <span className="min-w-0">{tidyText(trace, i.text)}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

export function AlternativesCard({ trace }: { trace: Trace }) {
  const s = step8(trace);
  if (!s.alternatives?.length) return null;
  const persona = trace.inputs.persona;
  const evalAge = Math.min(90, persona.horizon_age);
  return (
    <Card>
      <CardTitle
        icon={<ListChecks size={16} />}
        title="Alternatives considered"
        hint="Reasonably available alternatives, including keeping today's plan, on the same yardsticks (Reg BI care obligation)."
      />
      <div className="overflow-x-auto">
        <table className="num w-full min-w-[760px] text-xs">
          <thead>
            <tr className="border-b border-line/[0.08] text-left text-ink-400">
              <th className="py-2 pr-3 font-medium">Option</th>
              <th className="py-2 pr-3 font-medium">Type</th>
              <th className="py-2 pr-3 text-right font-medium">Risk-adj. spending</th>
              <th className="py-2 pr-3 text-right font-medium">Bad case at {evalAge}</th>
              <th className="py-2 pr-3 text-right font-medium">Lasts to {persona.horizon_age}</th>
              <th className="py-2 pr-3 text-right font-medium">Switch cost</th>
              <th className="py-2 pr-3 text-right font-medium">Fund fees</th>
              <th className="py-2 font-medium">Not chosen because</th>
            </tr>
          </thead>
          <tbody>
            {s.alternatives.map((a) => (
              <tr key={a.id} className={`border-b border-line/[0.05] ${a.role === "recommended" ? "bg-best/[0.06]" : ""}`}>
                <td className={`py-2 pr-3 font-sans font-medium ${a.role === "recommended" ? "text-best" : "text-ink-200"}`} title={a.label}>
                  <span className="block capitalize">{a.role.replaceAll("_", " ")}</span>
                  <span className="block max-w-[260px] truncate text-xs font-normal text-ink-400">{planName(trace, a.id)}</span>
                </td>
                <td className="py-2 pr-3 font-sans text-ink-400">{a.type}</td>
                <td className="py-2 pr-3 text-right text-ink-100">{a.ce != null ? `${usd(a.ce)}/yr` : "–"}</td>
                <td className="py-2 pr-3 text-right text-ink-300">{usd(a.p10 ?? 0)}</td>
                <td className="py-2 pr-3 text-right text-ink-300">{pct(a.success, 1)}</td>
                <td className="py-2 pr-3 text-right text-ink-300">{usd(a.switching_cost)}</td>
                <td className="py-2 pr-3 text-right text-ink-300">{pct(a.fee_rate, 2)}</td>
                <td className="py-2 font-sans text-ink-400">{a.why_not || (a.role === "recommended" ? "recommended" : "lower risk-adjusted spending")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ListCard({ icon, title, hint, items, small = false }: { icon: React.ReactNode; title: string; hint: string; items?: string[]; small?: boolean }) {
  if (!items?.length) return null;
  return (
    <Card>
      <CardTitle icon={icon} title={title} hint={hint} />
      <ul className={"space-y-2 leading-relaxed " + (small ? "text-xs text-ink-400" : "text-[13px] text-ink-300")}>
        {items.map((t) => (
          <li key={t} className="flex gap-2.5">
            <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-ink-500" />
            <span className="min-w-0">{t}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export const SureCard = ({ trace }: { trace: Trace }) => (
  <ListCard icon={<Gauge size={16} />} title="How sure are we" hint="The verdict under other risk attitudes, fresh futures, other forecasts and a crisis." items={step8(trace).sensitivity} />
);

export const MonitoringCard = ({ trace }: { trace: Trace }) => (
  <ListCard icon={<Radar size={16} />} title="Keeping the plan on track" hint="Rebalancing bands and the events that call for a new analysis." items={step8(trace).monitoring} />
);

export const DisclosuresCard = ({ trace }: { trace: Trace }) => (
  <ListCard
    icon={<ScrollText size={16} />}
    title="Important information"
    hint="What FINRA Rule 2214 asks an investment analysis tool to disclose: methodology, assumptions, limitations, that results vary, and the investments considered."
    items={step8(trace).disclosures}
    small
  />
);
