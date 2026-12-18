import { Calculator, SlidersHorizontal } from "lucide-react";
import type { ReactNode } from "react";
import { pct } from "../lib/format";
import type { Trace } from "../lib/types";
import { Card, CardTitle } from "./ui";

/* Step 4: the retirement choices in the plan grid, and why (claiming optimiser, pension forms, engine rules). */

const PENSION_LABEL: Record<string, string> = {
  annuity: "single-life annuity",
  joint_50: "joint & 50% survivor",
  joint_100: "joint & 100% survivor",
  lump_sum: "lump sum to IRA",
};
const WD_LABEL: Record<string, string> = {
  taxable_first: "taxable first",
  bracket_12: "fill 12% bracket",
  bracket_22: "fill 22% bracket",
  owl: "Owl optimiser",
};

interface RC {
  couple?: boolean;
  survivor_spending_share?: number;
  claiming?: {
    rate: number;
    rate_source: string;
    own: (number | null)[];
    chosen: (number | null)[][];
    top: { claim_age: number; spouse_claim_age: number | null; expected_pv: number; vs_best: number }[];
    n_scored: number;
    error?: string;
  };
  pension?: { elections: string[]; legal_default?: string; scored: { form: string; annual_benefit: number; expected_pv: number }[] };
  aca?: { years: [number, number]; conversion_cap: boolean; own_quote: number | null };
  conversion_irmaa_cap?: boolean;
}

export function RetirementChoices({
  trace,
  nMixes,
  lever,
}: {
  trace: Trace;
  nMixes: number;
  lever: (label: string, vals: string[]) => ReactNode;
}) {
  const opt = trace.optimizer as unknown as {
    policy_levers: {
      ss_claim_pairs?: (number | null)[][];
      ss_claim_ages: number[];
      db_elections: string[];
      roth_conversion_brackets: (number | null)[];
      withdrawal_strategies?: string[];
    };
    n_policies: number;
    candidates: unknown[];
    retirement_choices?: RC;
    duplicates?: Record<string, string>;
    n_plans_built?: number;
  };
  const lv = opt.policy_levers;
  const rc = opt.retirement_choices ?? {};
  const pairs = lv.ss_claim_pairs ?? lv.ss_claim_ages.map((a) => [a, null]);
  const money = (x: number) => `$${Math.round(x).toLocaleString("en-US")}`;
  const nDup = Object.keys(opt.duplicates ?? {}).length;
  return (
    <Card>
      <CardTitle
        icon={<SlidersHorizontal size={16} />}
        title="Retirement choices that apply"
        hint="Choices that interact are all tried together. Social Security ages and the pension form are first scored on expected lifetime value (mortality, spousal and survivor rules); the best go into the grid."
      />
      <div className="grid gap-3 @xl:grid-cols-2 @4xl:grid-cols-4">
        {lever(
          rc.couple ? "Social Security (client / spouse)" : "Social Security claim age",
          pairs.map(([a, b]) => (b != null ? `${a} / ${b}` : `age ${a}`)),
        )}
        {lever("Pension", lv.db_elections.map((e) => PENSION_LABEL[e] ?? e))}
        {lever("Roth conversion", lv.roth_conversion_brackets.map((b) => (b == null ? "none" : `fill ${pct(b)} bracket`)))}
        {lever("Withdrawal order", (lv.withdrawal_strategies ?? []).map((w) => WD_LABEL[w] ?? w))}
      </div>

      <div className="mt-4 grid gap-3 @2xl:grid-cols-2">
        {rc.claiming && !rc.claiming.error && (
          <div className="min-w-0 rounded-xl border border-line/[0.05] bg-ink-850/60 p-3.5 text-xs text-ink-300">
            <div className="label mb-2">Social Security claiming ages: expected lifetime value</div>
            <p className="mb-2 leading-relaxed">
              {rc.claiming.n_scored} {rc.couple ? "pairs of claiming ages" : "claiming ages"} scored with the US life table
              {rc.couple ? ", spousal top-ups and survivor benefits" : ""}, discounted at the {rc.claiming.rate_source}.
            </p>
            <div className="overflow-x-auto">
              <table className="num w-full text-[11px]">
                <thead>
                  <tr className="text-left text-ink-500">
                    <th className="py-0.5 font-medium">{rc.couple ? "Client / spouse" : "Age"}</th>
                    <th className="py-0.5 font-medium">Expected value</th>
                    <th className="py-0.5 font-medium">vs best</th>
                  </tr>
                </thead>
                <tbody>
                  {rc.claiming.top.slice(0, 5).map((r) => (
                    <tr key={`${r.claim_age}-${r.spouse_claim_age}`} className="border-t border-line/[0.05] text-ink-200">
                      <td className="py-0.5">{r.spouse_claim_age != null ? `${r.claim_age} / ${r.spouse_claim_age}` : r.claim_age}</td>
                      <td className="py-0.5">{money(r.expected_pv)}</td>
                      <td className="py-0.5">{Math.abs(r.vs_best) < 0.5 ? "best" : money(r.vs_best)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-ink-500">
              The client's own choice ({rc.claiming.own.filter((x) => x != null).join(" / ")}) is always tested too.
            </p>
          </div>
        )}
        <div className="min-w-0 space-y-3">
          {rc.pension && (
            <div className="rounded-xl border border-line/[0.05] bg-ink-850/60 p-3.5 text-xs text-ink-300">
              <div className="label mb-2">Pension forms</div>
              <ul className="space-y-0.5">
                {rc.pension.scored.map((f) => (
                  <li key={f.form} className="num flex flex-wrap justify-between gap-x-3">
                    <span>{PENSION_LABEL[f.form] ?? f.form}</span>
                    <span className="text-ink-200">
                      {money(f.annual_benefit)}/yr · value {money(f.expected_pv)}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-ink-500">
                Joint forms without a plan quote are priced by actuarial equivalence; on a tie the legal default for a married client (
                {PENSION_LABEL[rc.pension.legal_default ?? "joint_50"]}) is tested, plus the lump sum.
              </p>
            </div>
          )}
          <div className="rounded-xl border border-line/[0.05] bg-ink-850/60 p-3.5 text-xs leading-relaxed text-ink-300">
            <div className="label mb-2">Rules the engine applies to every plan</div>
            {rc.couple && (
              <p>
                Each simulated future draws when each spouse dies (US life table). After the first death the survivor keeps the larger
                Social Security benefit, files single, and spends {pct(rc.survivor_spending_share ?? 0.71, 0)} of the couple's budget.
              </p>
            )}
            {rc.aca && (
              <p className="mt-1">
                Ages {rc.aca.years[0]} to {rc.aca.years[1]}: Marketplace health insurance with the 2026 premium tax credit (none above 400% of
                the poverty line){rc.aca.conversion_cap ? "; Roth conversions stop below that cliff" : ""}.
              </p>
            )}
            {rc.conversion_irmaa_cap && <p className="mt-1">From 63, Roth conversions stop below the first Medicare IRMAA threshold.</p>}
          </div>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-3 rounded-xl border border-line/[0.05] bg-ink-850/60 p-3.5 text-sm">
        <Calculator size={16} className="shrink-0 text-ink-400" />
        <span className="num text-ink-100">
          {nMixes} mixes (incl. current) × {opt.n_policies} choices = {opt.n_plans_built ?? opt.candidates.length} plans
        </span>
        {nDup > 0 && (
          <span className="text-xs text-ink-400">
            {nDup} of them are identical to another plan (a wider withdrawal bracket that never binds) and are simulated once
          </span>
        )}
      </div>
    </Card>
  );
}
