import { annualReturn } from "../lib/returns";
import { clsx } from "clsx";
import { motion } from "motion/react";
import { ArrowRight, ArrowRightLeft, Activity, Hourglass, Landmark, Receipt, Wallet } from "lucide-react";
import { useState } from "react";
import { AccountsChart, DepletionChart, FanChart, IncomeTaxChart } from "../components/charts";
import { PlanPicker } from "../components/CandidateStrip";
import { PageFrame } from "../components/PageFrame";
import { AllocationBar, Badge, Button, Card, CardTitle, Stat } from "../components/ui";
import { ACCOUNT_COLOR, C, productColor } from "../lib/colors";
import { pct, signed, usd } from "../lib/format";
import { ACCOUNT_LABEL, type Trace } from "../lib/types";

export function EngineStage({
  trace,
  selected,
  onSelect,
  tab,
  onTab,
  onLedger,
}: {
  trace: Trace;
  selected: string;
  onSelect: (id: string) => void;
  tab: string;
  onTab: (t: string) => void;
  onLedger: () => void;
}) {
  const [showPaths, setShowPaths] = useState(false);
  const order = trace.meta.product_order;
  const cand = trace.optimizer.candidates.find((c) => c.id === selected)!;
  const e = trace.engine[selected];
  const ciId = trace.recommendation.ci_id;
  const ci = trace.engine[ciId];
  const { persona, total_value: total } = trace.inputs;
  const ages = trace.meta.ages;
  const h = String(persona.horizon_age);
  const isCi = selected === ciId;
  const color = isCi ? C.ci : C.eq;
  const mm = (trace.meta as unknown as { market_model?: { text: string[] } }).market_model;
  const ex = e as unknown as {
    success_lifetime?: number | null;
    inflation?: { model: string; price_level_end?: number[] | null };
  };
  const snapshotAges = [60, 70, 80, 90].filter((a) => a >= persona.age && a <= persona.horizon_age);

  const snapshot = (
    <Card>
      <CardTitle icon={<Receipt size={16} />} title="Snapshot at key ages" hint="After-tax, today's dollars. Bad case = 1 future in 10 does worse." />
      <table className="num w-full text-[13px]">
        <thead>
          <tr className="text-left text-xs text-ink-400">
            <th className="pb-2 font-sans font-medium">Age</th>
            <th className="pb-2 text-right font-sans font-medium">Median</th>
            <th className="pb-2 text-right font-sans font-medium">Bad case</th>
            <th className="pb-2 text-right font-sans font-medium">Short</th>
          </tr>
        </thead>
        <tbody>
          {snapshotAges.map((a) => {
            const idx = a - persona.age;
            return (
              <tr key={a} className="border-t border-line/[0.06]">
                <td className="py-2.5 text-ink-300">{a}</td>
                <td className="py-2.5 text-right text-ink-100">{usd(e.bands.p50[idx])}</td>
                <td className="py-2.5 text-right text-ink-300">{usd(e.bands.p10[idx])}</td>
                <td className={clsx("py-2.5 text-right", e.depleted_share[idx] > 0.15 ? "text-bad" : "text-ink-300")}>{pct(e.depleted_share[idx])}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Card>
  );

  return (
    <PageFrame
      page="engine"
      tab={tab}
      onTab={onTab}
      description={
        <>
          For the plan you pick, the engine works out the one-time cost of switching, then simulates {trace.meta.n_paths.toLocaleString()} market futures year by year from age{" "}
          {persona.age} to {persona.horizon_age}, with federal and {trace.inputs.state.name} tax on every dollar. Every plan faces the same futures.
        </>
      }
      toolbar={
        <div className="flex flex-col gap-2.5 @6xl:flex-row @6xl:items-center">
          <div className="w-full max-w-[460px] shrink-0">
            <PlanPicker trace={trace} selected={selected} onSelect={onSelect} />
          </div>
          <div className="flex min-w-0 flex-wrap gap-1.5">
            {cand.policy.text.map((t) => (
              <Badge key={t} tone="accent">
                {t}
              </Badge>
            ))}
            <Badge tone="muted">RMDs from {trace.meta.rmd_start_age}</Badge>
          </div>
        </div>
      }
    >
      {tab === "outcomes" && (
        <>
          <div className="grid grid-cols-2 gap-3 @xl:grid-cols-4">
            <Stat label="Switching cost" value={usd(e.switch.total)} sub={pct(e.switch.total / total, 2) + " of portfolio"} tone={e.switch.total > 0 ? "warn" : "default"} />
            <Stat
              label={annualReturn(e).compound ? "Return a year (annualised)" : "Expected net return"}
              value={pct(annualReturn(e).value, 2)}
              sub={
                annualReturn(e).compound
                  ? `typical future, after fees · average ${pct(annualReturn(e).mean, 2)}${isCi ? "" : ` · today ${pct(annualReturn(ci).value, 2)}`}`
                  : "per year, after fees"
              }
            />
            <Stat label="Fund fees" value={pct(e.fee_rate, 2)} sub={`weighted per year${isCi ? "" : ` · was ${pct(ci.fee_rate, 2)}`}`} />
            <Stat label="Volatility" value={pct(e.volatility, 1)} sub={`limit ${pct(persona.max_volatility, 1)}`} tone={e.volatility > persona.max_volatility + 1e-9 ? "bad" : "default"} />
            <Stat
              label={`Spending met to ${h}`}
              value={pct(e.success_probability)}
              sub={`95% range ${pct(e.success_ci[0])}–${pct(e.success_ci[1])}${ex.success_lifetime != null ? ` · lifetime ${pct(ex.success_lifetime)}` : ""}`}
              tone={e.success_probability >= persona.min_success_probability ? "good" : "bad"}
            />
            <Stat
              label="Lifetime tax (median)"
              value={usd(e.lifetime_tax)}
              sub={isCi ? (e.penalties > 1 ? `incl. ~${usd(e.penalties)} penalties` : "federal + state") : `${signed(e.lifetime_tax - ci.lifetime_tax, usd)} vs today`}
            />
            <Stat label="Medicare IRMAA" value={usd(e.irmaa_total)} sub={e.irmaa_total > 0 ? "extra premiums, whole plan" : "no surcharge"} tone={e.irmaa_total > 0 ? "warn" : "default"} />
            <Stat label={`After-tax wealth at ${h}`} value={usd(e.median_at[h])} sub={isCi ? "median, today's dollars" : `${signed(e.median_at[h] - ci.median_at[h], usd)} vs today`} />
          </div>
          <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1fr)_360px]">
            <Card>
              <CardTitle
                icon={<Activity size={16} />}
                title="Simulated wealth over the client's life"
                hint="After-tax wealth (pre-tax balances less heirs' tax). Bands: middle 50% and 80% of futures. Solid: median. Dashed: today's plan's median."
                right={
                  <Button size="sm" variant={showPaths ? "accent" : "secondary"} onClick={() => setShowPaths((s) => !s)} aria-pressed={showPaths}>
                    {showPaths ? "Hide" : "Show"} sample futures
                  </Button>
                }
              />
              <FanChart ages={ages} data={e} compare={isCi ? undefined : ci} color={color} retirementAge={persona.retirement_age} showPaths={showPaths} height={340} />
            </Card>
            {snapshot}
          </div>
        </>
      )}

      {tab === "switch" && (
        <Card>
          <CardTitle
            icon={<ArrowRightLeft size={16} />}
            title="Switching from today's portfolio"
            hint="Only the amount sold pays costs: exit or surrender charge on everything sold; tax only on gains sold in the taxable account, at the rate for that product type."
            right={
              <>
                {cand.is_ci && <Badge tone="warn">no trades: current holdings</Badge>}
                <Button size="sm" variant="secondary" onClick={onLedger}>
                  Holding-by-holding ledger <ArrowRight size={14} />
                </Button>
              </>
            }
          />
          <div className="space-y-5">
            <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
              <div className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-start gap-3 self-center">
                <div className="min-w-0">
                  <div className="label mb-2">Today</div>
                  <AllocationBar weights={trace.inputs.current_weights} order={order} height={12} showLabels />
                </div>
                <ArrowRight className="mt-6 text-ink-500" size={18} />
                <div className="min-w-0">
                  <div className="label mb-2">Target</div>
                  <AllocationBar weights={cand.weights} order={order} height={12} showLabels />
                </div>
              </div>
              <div className="inset p-4">
                <Waterfall total={total} tax={e.switch.tax} exit={e.switch.exit} />
              </div>
            </div>
              <div className="overflow-x-auto rounded-lg border border-line/[0.07]">
                <table className="w-full min-w-[720px] text-xs">
                  <thead className="bg-ink-850 text-ink-400">
                    <tr>
                      {["Account", "Product", "Now", "Target", "Trade", "Gain share", "Tax rate", "Tax", "Exit"].map((t) => (
                        <th key={t} className="px-3 py-2 text-left font-medium first:pl-4">
                          {t}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="num">
                    {e.switch.by_product.map((r, i) => (
                      <motion.tr
                        key={r.account + r.product_id + selected}
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        transition={{ delay: Math.min(i, 12) * 0.03 }}
                        className="border-t border-line/[0.05]"
                      >
                        <td className="px-3 py-2.5 pl-4 font-sans text-ink-300">
                          <span className="mr-1.5 inline-block h-2 w-2 rounded-sm" style={{ background: ACCOUNT_COLOR[r.account] }} />
                          {ACCOUNT_LABEL[r.account]}
                        </td>
                        <td className="px-3 font-sans font-medium" style={{ color: productColor(order, r.product_id) }}>
                          {r.product_id}
                        </td>
                        <td className="px-3 text-ink-300">{usd(r.current_value)}</td>
                        <td className="px-3 text-ink-300">{usd(r.target_value_before_costs)}</td>
                        <td className="px-3">
                          {r.sold > 0 ? <span className="text-bad">sell {usd(r.sold)}</span> : r.bought > 0 ? <span className="text-best">buy {usd(r.bought)}</span> : <span className="text-ink-500">hold</span>}
                        </td>
                        <td className="px-3 text-ink-300">{r.sold > 0 && r.account === "taxable" ? pct(r.gain_fraction, 1) : "–"}</td>
                        <td className="px-3 text-ink-300">{r.sold > 0 && r.account === "taxable" ? pct(r.tax_rate, 1) : "–"}</td>
                        <td className={clsx("px-3", r.tax > 0 ? "text-ci" : "text-ink-500")}>{r.tax > 0 ? usd(r.tax) : "–"}</td>
                        <td className={clsx("px-3", r.exit > 0 ? "text-ci" : "text-ink-500")}>{r.exit > 0 ? usd(r.exit) : "–"}</td>
                      </motion.tr>
                    ))}
                  </tbody>
                </table>
              </div>
          </div>
        </Card>
      )}

      {tab === "cashflow" && (
        <div className="grid gap-5 @4xl:grid-cols-2">
          <Card>
            <CardTitle
              icon={<Landmark size={16} />}
              title="Income, RMDs and taxes each year"
              hint="Median per year, today's dollars. Bars: Social Security, DB pension, required minimum distributions, Roth conversions. Red line: tax paid (federal + state + penalties). Dashed amber: Medicare IRMAA surcharge."
            />
            <IncomeTaxChart ages={ages} data={e} height={320} />
          </Card>
          <Card>
            <CardTitle
              icon={<Wallet size={16} />}
              title="Where the money sits"
              hint="Median balance in each account (pre-tax). Withdrawals come from taxable first, then 401(k), IRA and Roth; conversions move IRA money to Roth."
            />
            <AccountsChart ages={ages} data={e} accounts={trace.meta.accounts} colors={ACCOUNT_COLOR} height={320} />
          </Card>
        </div>
      )}

      {tab === "shortfall" && (
        <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1fr)_360px]">
          <Card>
            <CardTitle icon={<Hourglass size={16} />} title="How often spending falls short" hint="Share of simulated futures where the client could not meet spending (after tax) in some year, by each age." />
            <DepletionChart
              ages={ages}
              height={320}
              series={[
                { key: "sel", label: isCi ? "Today's plan" : "Selected plan", color, values: e.depleted_share },
                ...(isCi ? [] : [{ key: "ci", label: "Today's plan", color: C.ci, values: ci.depleted_share, dashed: true }]),
              ]}
            />
          </Card>
          {snapshot}
        </div>
      )}

      {tab === "model" && (
        <Card>
          <CardTitle
            icon={<Activity size={16} />}
            title="What the simulation assumes"
            hint="The market model every plan is simulated on (step 6). Change it in Run settings."
            right={
              ex.inflation?.price_level_end ? (
                <Badge tone="muted">
                  prices by {persona.horizon_age}: ×{ex.inflation.price_level_end[1].toFixed(1)} (10–90%: ×{ex.inflation.price_level_end[0].toFixed(1)}–
                  {ex.inflation.price_level_end[2].toFixed(1)})
                </Badge>
              ) : undefined
            }
          />
          {mm ? (
            <ul className="grid gap-x-8 gap-y-2 text-[13px] leading-relaxed text-ink-300 @xl:grid-cols-2">
              {mm.text.filter(Boolean).map((t) => (
                <li key={t} className="flex gap-2.5">
                  <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-eq" />
                  {t}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[13px] text-ink-400">This run did not record a market-model description.</p>
          )}
        </Card>
      )}
    </PageFrame>
  );
}

function Waterfall({ total, tax, exit }: { total: number; tax: number; exit: number }) {
  const invested = total - tax - exit;
  const steps = [
    { label: "Portfolio today", value: total, from: 0, to: total, color: "bg-ink-400" },
    { label: "Capital-gains tax", value: -tax, from: invested + exit, to: total, color: "bg-ci" },
    { label: "Exit charges", value: -exit, from: invested, to: invested + exit, color: "bg-bad" },
    { label: "Invested in new plan", value: invested, from: 0, to: invested, color: "bg-best" },
  ];
  // Zoom the axis so small costs are visible.
  const lo = Math.max(0, invested - Math.max(tax + exit, total * 0.01) * 3);
  const scale = (v: number) => ((v - lo) / (total - lo)) * 100;
  return (
    <div>
      <div className="label mb-3">Where the money goes</div>
      <div className="space-y-3">
        {steps.map((s, i) => (
          <div key={s.label}>
            <div className="mb-1 flex justify-between text-xs">
              <span className="text-ink-300">{s.label}</span>
              <span className={clsx("num", s.value < 0 ? "text-ci" : "text-ink-100")}>{s.value < 0 ? `-${usd(-s.value)}` : usd(s.value)}</span>
            </div>
            <div className="relative h-5 rounded bg-ink-850">
              <motion.div
                initial={{ opacity: 0, scaleX: 0 }}
                animate={{ opacity: 1, scaleX: 1 }}
                transition={{ delay: 0.1 + i * 0.12, duration: 0.5 }}
                style={{
                  left: `${scale(Math.max(lo, s.from))}%`,
                  width: `${Math.max(0.6, scale(s.to) - scale(Math.max(lo, s.from)))}%`,
                  transformOrigin: "left",
                }}
                className={clsx("absolute inset-y-0 rounded", s.color)}
              />
            </div>
          </div>
        ))}
      </div>
      <p className="mt-3 text-[11px] text-ink-500">Axis starts at {usd(lo)} so small costs are visible.</p>
    </div>
  );
}
