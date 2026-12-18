import { Sparkles, UserRound, Wallet } from "lucide-react";
import { useMemo } from "react";
import { pct, usd } from "../lib/format";
import { deferralLimit, rmdStartAge, SS_FACTOR } from "../lib/playbook";
import type { DBPension, Inputs, MarketSummary, Persona, Policy, Product, RiskInfo, StateRow, Trace } from "../lib/types";
import { HoldingsCard } from "../components/HoldingsCard";
import { DocumentsPanel } from "../components/DocumentsPanel";
import { PolicyCard } from "../components/PolicyCard";
import { ProductShelf } from "../components/ProductShelf";
import { RiskCard, useRiskProfile } from "../components/RiskCard";
import { BalanceSheetCard } from "../components/Step8Panel";
import { PageFrame, Split } from "../components/PageFrame";
import { Badge, Button, Card, CardTitle, EmptyState, KV, NumberField, SelectField, Toggle } from "../components/ui";

/* ---------------------------------------------------------------- Client profile (step 1) */

export function ClientStage({
  inputs,
  states,
  risk,
  onChange,
  tab,
  onTab,
  trace,
  hasRun,
  loading,
  onRun,
  canRun,
  clientId,
  catalogue,
  market,
  policy,
  policyOn,
}: {
  inputs: Inputs;
  states: StateRow[];
  risk?: RiskInfo;
  onChange: (i: Inputs) => void;
  tab: string;
  onTab: (t: string) => void;
  trace: Trace | null;
  hasRun: boolean;
  loading: boolean;
  onRun: () => void;
  canRun: boolean;
  clientId: string;
  /** the firm's catalogue, to show which products this client changed */
  catalogue: Product[];
  market?: MarketSummary;
  policy: Policy | null;
  policyOn: boolean;
}) {
  const { persona, products } = inputs;
  const live = useRiskProfile(persona);
  const patchPersona = (patch: Partial<Persona>) => onChange({ ...inputs, persona: { ...persona, ...patch } });
  const total = persona.current_portfolio.reduce((s, h) => s + h.value, 0);
  const level = live.res?.profile;
  const lim = live.res?.limits;
  const riskName = persona.risk_answers ? (level ? level.name : "…") : "Set by hand";
  const st = states.find((x) => x.code === persona.state);

  return (
    <PageFrame
      page="client"
      tab={tab}
      onTab={onTab}
      tabExtras={{ holdings: { count: persona.current_portfolio.length } }}
      description="Who the client is, what they need to spend, what they hold and which products their plans may use. Changes save as you type; the risk answers set the hard limits every plan must respect."
    >
      <Split
        full={tab === "products"}
        side={
          <>
            <Card>
              <CardTitle icon={<UserRound size={16} />} title="Client at a glance" />
              <div className="mb-3 text-[15px] font-semibold leading-snug text-ink-100">{persona.name || "Unnamed client"}</div>
              <KV
                rows={[
                  ["Age now → retire → plan to", `${persona.age} → ${persona.retirement_age} → ${persona.horizon_age}`],
                  ["Spending a year, after tax", usd(persona.annual_spending_real)],
                  ["Investments today", usd(total)],
                  ["Holdings", `${persona.current_portfolio.length} positions`],
                  ["State · filing", `${st?.code ?? persona.state} · ${persona.filing_status === "married_joint" ? "joint" : "single"}`],
                  ["Risk profile", riskName],
                  ["Volatility cap", pct(lim?.max_volatility ?? persona.max_volatility, 1)],
                  ["Success target", pct(persona.min_success_probability)],
                ]}
              />
            </Card>
            {!hasRun && (
              <Card>
                <CardTitle icon={<Sparkles size={16} />} title="Ready to analyse?" hint="When the profile looks right, run the analysis. It tests over a thousand plans against keeping today's portfolio." />
                <Button variant="primary" onClick={onRun} disabled={!canRun || loading} className="w-full">
                  {loading ? "Running…" : "Run the analysis"}
                </Button>
              </Card>
            )}
            {trace && <BalanceSheetCard trace={trace} compact />}
          </>
        }
      >
        {tab === "household" && <AboutCard persona={persona} states={states} patch={patchPersona} />}
        {tab === "income" && <IncomeCard persona={persona} patch={patchPersona} />}
        {tab === "risk" && <RiskCard persona={persona} risk={risk} live={live} step={0} onPatch={patchPersona} />}
        {tab === "holdings" && (
          <HoldingsCard holdings={persona.current_portfolio} products={products} step={0} onChange={(current_portfolio) => patchPersona({ current_portfolio })} />
        )}
        {tab === "products" && <ProductsTab inputs={inputs} onChange={onChange} catalogue={catalogue} market={market} policy={policy} policyOn={policyOn} hasRun={hasRun} />}
        {tab === "documents" && <DocumentsPanel clientId={clientId} clientName={persona.name || "this client"} />}
      </Split>
    </PageFrame>
  );
}

/* ---------------------------------------------------------------- Products this client's plans may use */

function ProductsTab({
  inputs,
  onChange,
  catalogue,
  market,
  policy,
  policyOn,
  hasRun,
}: {
  inputs: Inputs;
  onChange: (i: Inputs) => void;
  catalogue: Product[];
  market?: MarketSummary;
  policy: Policy | null;
  policyOn: boolean;
  hasRun: boolean;
}) {
  const { persona, products } = inputs;
  const shelfProducts = useMemo(
    () =>
      products.map((p) => {
        const mp = market?.products.find((x) => x.product_id === p.id);
        return !p.assumptions && mp?.method ? { ...p, assumptions: { method: mp.method, note: mp.basis } } : p;
      }),
    [products, market],
  );
  const order = useMemo(() => products.map((p) => p.id), [products]);
  const heldIds = useMemo(() => new Set(persona.current_portfolio.map((h) => h.product_id)), [persona.current_portfolio]);
  const coreIds = useMemo(() => new Set(policyOn && policy ? policy.core.ids : []), [policy, policyOn]);
  const changedIds = useMemo(() => {
    const firm = new Map(catalogue.map((p) => [p.id, JSON.stringify(p)]));
    return new Set(products.filter((p) => firm.has(p.id) && firm.get(p.id) !== JSON.stringify(p)).map((p) => p.id));
  }, [products, catalogue]);
  const resetAll = () => {
    const firm = new Map(catalogue.map((p) => [p.id, p]));
    onChange({ ...inputs, products: products.map((p) => firm.get(p.id) ?? p) });
  };
  return (
    <>
      <Card>
        <CardTitle
          title="Assumptions for this client"
          hint="The firm's market forecasts apply to every client. Inflation and any change you make to a product below are saved for this client only."
          right={
            changedIds.size > 0 ? (
              <Button size="sm" variant="ghost" onClick={resetAll}>
                Undo {changedIds.size} product change{changedIds.size === 1 ? "" : "s"}
              </Button>
            ) : undefined
          }
        />
        <div className="max-w-xs">
          <NumberField label="Inflation" kind="pct" value={persona.inflation} onChange={(v) => onChange({ ...inputs, persona: { ...persona, inflation: v } })} hint="J.P. Morgan: 2.4%" />
        </div>
      </Card>
      <ProductShelf
        products={shelfProducts}
        order={order}
        heldIds={heldIds}
        coreIds={coreIds}
        changedIds={changedIds}
        hasRun={hasRun}
        title="Products for this client"
        hint={`${products.length} products. Turn off "Open to new money" to keep a product out of this client's plans. Click a product for its sources, to change its numbers, or to test adding or removing it.`}
        onEdit={(id, patch) => onChange({ ...inputs, products: products.map((p) => (p.id === id ? { ...p, ...patch } : p)) })}
      />
    </>
  );
}

/* ---------------------------------------------------------------- House investment policy (firm-wide) */

export function PolicyStage({
  inputs,
  policy,
  policyOn,
  onPolicyChange,
  onPolicyOn,
  onPolicyReset,
  clientName,
}: {
  inputs: Inputs;
  policy: Policy | null;
  policyOn: boolean;
  onPolicyChange: (p: Policy) => void;
  onPolicyOn: (on: boolean) => void;
  onPolicyReset: () => void;
  /** the open client: changes are saved as an exception for them */
  clientName: string | null;
}) {
  return (
    <PageFrame
      page="policy"
      description={
        clientName
          ? `The firm's rules every candidate mix must respect: core funds, satellite limits, category caps. Changes here are saved as an exception for ${clientName} only; Reset returns to the house policy.`
          : "The firm's rules every candidate mix must respect: core funds, satellite limits, category caps and other house rules. Open a client to make an exception for them."
      }
    >
      {policy ? (
        <fieldset disabled={!clientName} className={clientName ? undefined : "opacity-80"}>
          <PolicyCard policy={policy} enabled={policyOn} products={inputs.products} onChange={onPolicyChange} onEnabled={onPolicyOn} onReset={onPolicyReset} />
        </fieldset>
      ) : (
        <EmptyState title="No house policy loaded">The engine did not send a house policy, so mixes use only the client's risk limits.</EmptyState>
      )}
    </PageFrame>
  );
}

function SubHead({ children }: { children: React.ReactNode }) {
  return <div className="label mb-2.5 text-eq">{children}</div>;
}

function AboutCard({ persona, states, patch }: { persona: Persona; states: StateRow[]; patch: (p: Partial<Persona>) => void }) {
  const st = states.find((s) => s.code === persona.state);
  return (
    <Card>
      <CardTitle icon={<UserRound size={16} />} title="Household" hint="Ages, spending need and where the client pays tax. The timeline shows when saving stops and income starts." />
      <Timeline persona={persona} />
      <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-3">
        <label className="col-span-2 block sm:col-span-3">
          <span className="label">Name</span>
          <input
            type="text"
            value={persona.name}
            onChange={(e) => patch({ name: e.target.value })}
            className="mt-1.5 w-full rounded-lg border border-line/[0.07] bg-ink-850 px-3 py-2 text-sm text-ink-100 outline-none transition hover:border-line/15 focus:border-eq/60 focus:ring-2 focus:ring-eq/20"
          />
        </label>
        <NumberField label="Age now" kind="int" value={persona.age} onChange={(v) => patch({ age: v })} hint={`RMDs from ${rmdStartAge(persona.age)}`} />
        <NumberField label="Retirement age" kind="int" value={persona.retirement_age} onChange={(v) => patch({ retirement_age: v })} />
        <NumberField label="Plan until age" kind="int" value={persona.horizon_age} onChange={(v) => patch({ horizon_age: v })} />
        <NumberField label="Spending / yr after tax" kind="usd" value={persona.annual_spending_real} onChange={(v) => patch({ annual_spending_real: v })} hint="today's dollars" />
        <SelectField
          label="Filing status"
          value={persona.filing_status}
          options={[
            { value: "married_joint", label: "Married, joint" },
            { value: "single", label: "Single" },
          ]}
          onChange={(v) => patch({ filing_status: v })}
        />
        <SelectField
          label="State"
          value={persona.state}
          options={states.map((s) => ({ value: s.code, label: `${s.name}${s.income_tax ? "" : " (no tax)"}` }))}
          onChange={(v) => patch({ state: v })}
        />
        <NumberField
          label="State tax rate"
          kind="pct"
          value={persona.state_tax_rate}
          disabled={st ? !st.income_tax : false}
          onChange={(v) => patch({ state_tax_rate: v })}
          hint="flat effective rate"
        />
      </div>
      {st && (
        <div className="mt-3 flex flex-wrap gap-1.5 text-[11px]">
          <Badge tone={st.ss === "exempt" ? "good" : "warn"}>Social Security: {st.ss === "exempt" ? "exempt" : "partly taxed"}</Badge>
          <Badge tone={ruleTone(st.pension.type)}>Pension: {ruleText(st.pension)}</Badge>
          <Badge tone={ruleTone(st.ira.type)}>401(k)/IRA: {ruleText(st.ira)}</Badge>
          {st.early_extra > 0 && <Badge tone="bad">+{pct(st.early_extra, 1)} early-withdrawal penalty</Badge>}
        </div>
      )}
      <details className="mt-4 text-xs text-ink-400">
        <summary className="cursor-pointer select-none hover:text-ink-200">Advanced</summary>
        <div className="mt-3 max-w-[260px]">
          <NumberField label="Heirs' tax on pre-tax $" kind="pct" value={persona.heir_tax_rate} onChange={(v) => patch({ heir_tax_rate: v })} hint="for after-tax wealth" />
        </div>
      </details>
    </Card>
  );
}

function IncomeCard({ persona, patch }: { persona: Persona; patch: (p: Partial<Persona>) => void }) {
  const limit = deferralLimit(persona.age);
  const db = persona.db_pension;
  const setDb = (p: Partial<DBPension>) => patch({ db_pension: { annual_benefit: 0, start_age: 65, lump_sum: 0, cola: false, ...(db ?? {}), ...p } });
  const claim = Math.min(70, Math.max(62, persona.ss_claim_age));
  return (
    <Card>
      <CardTitle icon={<Wallet size={16} />} title="Income & benefits" hint="Wages and 401(k) saving until retirement, then Social Security and any defined-benefit pension." />
      <div className="space-y-5">
        <div>
          <SubHead>Work</SubHead>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <NumberField label="Wages / yr" kind="usd" value={persona.annual_income} onChange={(v) => patch({ annual_income: v })} hint="until retirement" />
            <NumberField
              label="401(k) deferral / yr"
              kind="usd"
              value={persona.annual_401k_contribution}
              onChange={(v) => patch({ annual_401k_contribution: v })}
              hint={`2026 limit at ${persona.age}: ${usd(limit)}${persona.annual_401k_contribution > limit ? " (capped)" : ""}`}
            />
            <NumberField label="Employer match / yr" kind="usd" value={persona.employer_match} onChange={(v) => patch({ employer_match: v })} />
          </div>
        </div>
        <div>
          <SubHead>Social Security</SubHead>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <NumberField label="Benefit at 67 / yr" kind="usd" value={persona.social_security_fra_benefit} onChange={(v) => patch({ social_security_fra_benefit: v })} hint="household, today's dollars" />
            <NumberField
              label="Planned claim age"
              kind="int"
              value={persona.ss_claim_age}
              onChange={(v) => patch({ ss_claim_age: Math.min(70, Math.max(62, v)) })}
              hint={`${pct(SS_FACTOR[claim] ?? 1)} of full benefit; the model also tries 62/67/70`}
            />
            {persona.filing_status === "married_joint" && (
              <SelectField
                label="Couple's claiming rule"
                value={persona.ss_couple_strategy ?? "optimise"}
                options={[
                  { value: "optimise", label: "Engine picks the best ages" },
                  { value: "same_age", label: "Both claim at the same age" },
                  { value: "higher_earner_delays", label: "Higher earner claims no earlier" },
                ]}
                onChange={(v) => patch({ ss_couple_strategy: v as Persona["ss_couple_strategy"] })}
              />
            )}
            <Toggle
              label="Consider an income annuity"
              checked={persona.consider_annuity ?? false}
              onChange={(v) => patch({ consider_annuity: v })}
            />
          </div>
        </div>
        <div>
          <div className="mb-2.5 flex items-center justify-between">
            <span className="label text-eq">Defined-benefit pension</span>
            <Toggle
              label={db ? "has pension" : "no pension"}
              checked={!!db}
              onChange={(on) => patch({ db_pension: on ? { annual_benefit: 18000, start_age: 65, lump_sum: 0, cola: false } : null })}
            />
          </div>
          {db && (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <NumberField label="Benefit / yr" kind="usd" value={db.annual_benefit} onChange={(v) => setDb({ annual_benefit: v })} hint="dollars when paid" />
                <NumberField label="Starts at" kind="int" value={db.start_age} onChange={(v) => setDb({ start_age: v })} />
                <NumberField label="Lump-sum offer" kind="usd" value={db.lump_sum} onChange={(v) => setDb({ lump_sum: v })} hint="0 = none" />
              </div>
              <div className="mt-3">
                <Toggle label="Rises with inflation (COLA)" checked={db.cola} onChange={(v) => setDb({ cola: v })} />
              </div>
            </>
          )}
        </div>
      </div>
    </Card>
  );
}

function ruleTone(t: string): "good" | "warn" | "bad" {
  return t === "exempt" ? "good" : t === "exclusion" ? "warn" : "bad";
}

function ruleText(r: StateRow["pension"]): string {
  if (r.type === "exempt") return "exempt";
  if (r.type === "taxed") return "taxed";
  const amt = r.amount === "all" ? "all" : typeof r.amount === "number" ? usd(r.amount) : r.amount ? usd(Object.values(r.amount)[0]) : "";
  return `${amt} excluded${r.min_age ? ` at ${r.min_age}+` : ""}`;
}

function Timeline({ persona }: { persona: Persona }) {
  const { age, retirement_age: ret, horizon_age: end } = persona;
  const span = Math.max(1, end - age);
  const at = (a: number) => Math.min(100, Math.max(0, ((a - age) / span) * 100));
  const retPos = at(ret);
  const events = [
    { a: persona.ss_claim_age, label: "SS" },
    ...(persona.db_pension ? [{ a: persona.db_pension.start_age, label: "DB" }] : []),
    { a: rmdStartAge(age), label: "RMD" },
  ].filter((e) => e.a > age && e.a <= end);
  return (
    <div className="px-1">
      <div className="relative mt-10 h-2 rounded-full bg-ink-700">
        <div className="absolute inset-y-0 left-0 rounded-full bg-gradient-to-r from-eq/70 to-eq" style={{ width: `${retPos}%` }} />
        <div className="absolute inset-y-0 right-0 rounded-full bg-gradient-to-r from-bd/60 to-bd/30" style={{ left: `${retPos}%` }} />
        {events.map((e, i) => (
          <div
            key={e.label}
            className="absolute -translate-x-1/2 text-center"
            style={{ left: `${at(e.a)}%`, top: i % 2 ? -32 : -20 }}
          >
            <div className="num text-[10px] text-ink-400">
              {e.label} {e.a}
            </div>
            <div className="mx-auto w-px bg-line/30" style={{ height: i % 2 ? 24 : 12 }} />
          </div>
        ))}
        <Pin pos={0} label={`${age}`} sub="today" />
        <Pin pos={retPos} label={`${ret}`} sub="retire" />
        <Pin pos={100} label={`${end}`} sub="plan end" />
      </div>
      <div className="mt-12 flex justify-between text-[11px] text-ink-400">
        <span>Saving & growing · {ret - age} yrs</span>
        <span>
          Spending {usd(persona.annual_spending_real)}/yr · {end - ret} yrs
        </span>
      </div>
    </div>
  );
}

function Pin({ pos, label, sub }: { pos: number; label: string; sub: string }) {
  return (
    <div className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2" style={{ left: `${pos}%` }}>
      <div className="h-3.5 w-3.5 rounded-full border-2 border-ink-950 bg-ink-100" />
      <div className="absolute top-5 left-1/2 -translate-x-1/2 text-center whitespace-nowrap">
        <div className="num text-xs font-semibold text-ink-100">{label}</div>
        <div className="text-[11px] text-ink-400">{sub}</div>
      </div>
    </div>
  );
}
