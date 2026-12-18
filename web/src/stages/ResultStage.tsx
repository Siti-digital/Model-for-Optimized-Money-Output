import { GoalGapCallout } from "../components/GoalGap";
import { annualReturn } from "../lib/returns";
import { motion } from "motion/react";
import { AlertTriangle, ArrowRight, BookOpen, CheckCircle2, ClipboardList, Download, FileText, FlaskConical, GitBranch, Lightbulb, Scale, ShieldAlert } from "lucide-react";
import { FanChart } from "../components/charts";
import { AlternativesCard, CalendarCard, DisclosuresCard, MonitoringCard, SureCard, hasClientReport, openClientReport, downloadClientReport } from "../components/Step8Panel";
import { RunAIReview } from "../components/AIWork";
import { TransitionLedger } from "../components/TransitionLedger";
import { PageFrame } from "../components/PageFrame";
import { AllocationBar, Badge, Button, Card, CardTitle, Stat } from "../components/ui";
import { C } from "../lib/colors";
import { pct, signed, usd } from "../lib/format";
import type { Trace } from "../lib/types";
import { planName, tidyText } from "../lib/plan";

export function downloadTrace(trace: Trace) {
  const blob = new Blob([JSON.stringify(trace, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `momo-trace-${trace.inputs.persona.name.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/** The headline the whole app uses for the verdict. */
export function verdictHeadline(trace: Trace): string {
  const { best_id, ci_id, keep_current } = trace.recommendation;
  return keep_current ? (best_id === ci_id ? "Keep the current portfolio" : "Keep the holdings, change the plan") : `Move to ${planName(trace, best_id).replace(/^Glide path/, "a glide path")}`;
}

export function ReportButtons({ trace }: { trace: Trace }) {
  return (
    <>
      {hasClientReport(trace) && (
        <Button variant="secondary" onClick={() => openClientReport(trace)} title="Open the printable client report in a new tab">
          <FileText size={15} /> Client report
        </Button>
      )}
      <Button variant="ghost" onClick={() => downloadTrace(trace)} title="Download every number of this run as JSON">
        <Download size={15} /> Full trace (JSON)
      </Button>
    </>
  );
}

export function VerdictHero({ trace, compact = false, action }: { trace: Trace; compact?: boolean; action?: React.ReactNode }) {
  const { best_id, actions } = trace.recommendation;
  const { persona } = trace.inputs;
  const order = trace.meta.product_order;
  const bestC = trace.optimizer.candidates.find((c) => c.id === best_id)!;
  const fallback = trace.evaluator.fallback;
  return (
    <motion.section
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25 }}
      className="card relative overflow-hidden p-5 sm:p-6"
    >
      <div className={"absolute inset-y-0 left-0 w-1 " + (fallback ? "bg-ci" : "bg-best")} aria-hidden />
      <div className="grid gap-6 @2xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] @2xl:items-center">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
            {fallback ? (
              <Badge tone="warn">
                <AlertTriangle size={12} /> Best available, misses a limit
              </Badge>
            ) : (
              <Badge tone="good">
                <CheckCircle2 size={12} /> Meets every limit
              </Badge>
            )}
            <span className="text-ink-400">Recommendation for {persona.name}</span>
          </div>
          <h2 className="mt-2.5 text-2xl font-semibold tracking-tight text-ink-100 sm:text-[28px]">{verdictHeadline(trace)}</h2>
          <ul className="mt-3 space-y-1.5">
            {(compact ? actions.slice(0, 3) : actions).map((a) => (
              <li key={a} className="flex items-start gap-2 text-[13.5px] leading-relaxed text-ink-200">
                <CheckCircle2 size={15} className="mt-0.5 shrink-0 text-best" />
                {tidyText(trace, a)}
              </li>
            ))}
            {compact && actions.length > 3 && <li className="pl-6 text-xs text-ink-400">and {actions.length - 3} more actions in the action plan</li>}
          </ul>
          {action && <div className="mt-4 flex flex-wrap gap-2">{action}</div>}
        </div>
        <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-start gap-3 rounded-xl border border-line/[0.07] bg-ink-850 p-4">
          <div className="min-w-0">
            <div className="mb-2 text-xs font-semibold text-ci">Today</div>
            <AllocationBar weights={trace.inputs.current_weights} order={order} height={12} showLabels />
          </div>
          <ArrowRight className="mt-6 shrink-0 text-ink-500" size={18} aria-hidden />
          <div className="min-w-0">
            <div className="mb-2 text-xs font-semibold text-best">Recommended</div>
            <AllocationBar weights={bestC.weights} order={order} height={12} showLabels />
          </div>
        </div>
      </div>
    </motion.section>
  );
}

export function OutcomeStats({ trace }: { trace: Trace }) {
  const { best_id, ci_id } = trace.recommendation;
  const { persona } = trace.inputs;
  const h = String(persona.horizon_age);
  const best = trace.engine[best_id];
  const ci = trace.engine[ci_id];
  const be = trace.evaluator.checks[best_id].breakeven_age;
  const dPts = Math.round((best.success_probability - ci.success_probability) * 100);
  const rb = annualReturn(best);
  const rc = annualReturn(ci);
  return (
    <div className="grid grid-cols-2 gap-3 @2xl:grid-cols-4">
      <Stat
        label={rb.compound ? "Return a year (annualised)" : "Expected return a year"}
        value={pct(rb.value, 1)}
        tone={rb.value >= rc.value ? "good" : "default"}
        sub={`today ${pct(rc.value, 1)}${rb.p10 != null && rb.p90 != null ? ` · range ${pct(rb.p10, 1)}–${pct(rb.p90, 1)}` : ""} · after fees, before tax`}
      />
      <Stat label="Volatility" value={pct(best.volatility, 1)} sub={`today ${pct(ci.volatility, 1)} · cap ${pct(persona.max_volatility, 1)}`} />
      <Stat label={`Chance money lasts to ${h}`} value={signed(dPts, (n) => n.toFixed(0) + " pts")} tone={dPts >= 0 ? "good" : "bad"} sub={`${pct(ci.success_probability)} → ${pct(best.success_probability)}`} />
      <Stat label={`After-tax wealth at ${h}`} value={signed(best.median_at[h] - ci.median_at[h], usd)} tone={best.median_at[h] >= ci.median_at[h] ? "good" : "bad"} sub={`median ${usd(ci.median_at[h])} → ${usd(best.median_at[h])}`} />
      <Stat label={`Bad-case wealth at ${h}`} value={signed(best.p10_at[h] - ci.p10_at[h], usd)} tone={best.p10_at[h] >= ci.p10_at[h] ? "good" : "bad"} sub={`1 future in 10 · ${usd(ci.p10_at[h])} → ${usd(best.p10_at[h])}`} />
      <Stat label="Lifetime tax" value={signed(best.lifetime_tax - ci.lifetime_tax, usd)} tone={best.lifetime_tax <= ci.lifetime_tax ? "good" : "warn"} sub={`${usd(ci.lifetime_tax)} → ${usd(best.lifetime_tax)}`} />
      <Stat label="One-time switching cost" value={usd(best.switch.total)} tone={best.switch.total ? "warn" : "default"} sub={`tax ${usd(best.switch.tax)} · exit ${usd(best.switch.exit)}`} />
      <Stat label="Pulls ahead of today from" value={best_id === ci_id ? "–" : be ? `age ${be}` : "never"} sub="typical (median) future" />
    </div>
  );
}

export function ResultStage({ trace, tab, onTab, onGo, runId = null }: { trace: Trace; tab: string; onTab: (t: string) => void; onGo?: (screen: string) => void; runId?: string | null }) {
  const { best_id, ci_id, explanation, could_change, advisor_notes, suitability } = trace.recommendation;
  const { persona } = trace.inputs;
  const best = trace.engine[best_id];
  const ci = trace.engine[ci_id];
  const ledger = (trace as unknown as { transition?: { holdings?: unknown[] } }).transition?.holdings?.length;

  return (
    <PageFrame
      page="result"
      tab={tab}
      onTab={onTab}
      tabExtras={{ transition: { count: ledger || undefined }, notes: { count: advisor_notes.length || undefined } }}
      description="The top-ranked plan, compared directly with keeping today's portfolio, in words an advisor can pass to the client: what to do, why, how sure we are, and what must be disclosed."
      actions={<ReportButtons trace={trace} />}
    >
      {tab === "summary" && (
        <>
          <VerdictHero trace={trace} />
          <GoalGapCallout trace={trace} />
          <OutcomeStats trace={trace} />
          <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
            <Card>
              <CardTitle icon={<Lightbulb size={16} />} title="Why this plan" />
              <ol className="space-y-3">
                {explanation.map((t, i) => (
                  <li key={i} className="flex gap-3 text-[13.5px] leading-relaxed text-ink-200">
                    <span className="num mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-md bg-eq/10 text-[11px] font-semibold text-eq">{i + 1}</span>
                    {tidyText(trace, t)}
                  </li>
                ))}
              </ol>
              {could_change.length > 0 && (
                <div className="mt-5 border-t border-line/[0.07] pt-4">
                  <div className="mb-2.5 flex items-center gap-2 text-[13px] font-semibold text-ink-200">
                    <GitBranch size={14} /> What could change this
                  </div>
                  <ul className="space-y-2">
                    {could_change.map((t, i) => (
                      <li key={i} className="flex gap-2.5 text-[13px] leading-relaxed text-ink-400">
                        <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-ink-500" />
                        {tidyText(trace, t)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Card>
            <Card>
              <CardTitle
                title="Recommended vs. today over the client's life"
                hint="After-tax wealth in today's dollars. Green: recommended plan (bands = middle 50% and 80% of futures). Dashed amber: today's plan, typical future."
              />
              <FanChart ages={trace.meta.ages} data={best} compare={best_id === ci_id ? undefined : ci} color={C.best} retirementAge={persona.retirement_age} height={340} />
            </Card>
          </div>
        </>
      )}

      {tab === "transition" && <TransitionLedger trace={trace} />}

      {tab === "actions" && (
        <div className="grid gap-5 @6xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <CalendarCard
            trace={trace}
            actions={
              hasClientReport(trace) && (
                <>
                  <Button size="sm" variant="secondary" onClick={() => openClientReport(trace)}>
                    <FileText size={14} /> Open client report
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => downloadClientReport(trace)}>
                    <Download size={14} /> Download
                  </Button>
                </>
              )
            }
          />
          <AlternativesCard trace={trace} />
        </div>
      )}

      {tab === "confidence" && (
        <div className="grid gap-5 @4xl:grid-cols-2">
          <SureCard trace={trace} />
          <StressCard trace={trace} />
          <Card>
            <CardTitle icon={<ShieldAlert size={16} />} title="Suitability" hint="Why this plan fits the client's risk profile, and what must be documented." />
            <ul className="space-y-2">
              {suitability.map((t, i) => (
                <li key={i} className="flex gap-2.5 text-[13px] leading-relaxed text-ink-300">
                  <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-best" />
                  {tidyText(trace, t)}
                </li>
              ))}
            </ul>
          </Card>
          <MonitoringCard trace={trace} />
        </div>
      )}

      {tab === "ai" && <RunAIReview trace={trace} runId={runId} onGo={onGo} />}

      {tab === "notes" && (
        <>
          <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
            <Card>
              <CardTitle icon={<ClipboardList size={16} />} title="Advisor notes from the playbooks" hint="Rules that need a human: disclosures, deadlines and trade-offs the model flags but cannot decide." />
              <div className="grid gap-3 @xl:grid-cols-2">
                {advisor_notes.map((n) => (
                  <div key={n.title} className="inset p-3">
                    <div className="text-[13px] font-semibold text-ink-100">{n.title}</div>
                    <p className="mt-1 text-xs leading-relaxed text-ink-300">{n.text}</p>
                    <div className="mt-2 text-[11px] text-ink-500">{n.source}</div>
                  </div>
                ))}
              </div>
              {trace.evaluator.checks[best_id].warnings.length > 0 && (
                <div className="mt-4 flex flex-wrap gap-1.5">
                  {trace.evaluator.checks[best_id].warnings.map((w) => (
                    <Badge key={w} tone="warn">
                      {w}
                    </Badge>
                  ))}
                </div>
              )}
            </Card>
            <TaxRulesCard trace={trace} />
          </div>
          <Card>
            <CardTitle
              icon={<BookOpen size={16} />}
              title="Assumptions behind these numbers"
              hint="Shown so nothing is hidden. Tax rules and limits come from the finance team's playbooks; expected returns are still assumptions."
            />
            <ul className="grid gap-x-8 gap-y-2 @xl:grid-cols-2">
              {trace.assumptions.map((a) => (
                <li key={a} className="flex gap-2.5 text-xs leading-relaxed text-ink-400">
                  <span className="mt-[6px] h-1 w-1 shrink-0 rounded-full bg-eq" />
                  {a}
                </li>
              ))}
            </ul>
            <p className="mt-4 text-[11px] text-ink-500">
              {trace.meta.n_paths.toLocaleString()} simulated futures · seed {trace.meta.seed} · {trace.meta.units}. Simulated results are not a guarantee of future
              performance.
            </p>
          </Card>
          <DisclosuresCard trace={trace} />
        </>
      )}
    </PageFrame>
  );
}

const ASSET_LABEL: Record<string, string> = {
  equity: "Equity",
  bond: "Bonds",
  gold: "Gold",
  commodity: "Commodities",
  single_commodity: "Single commodity",
};

function StressCard({ trace }: { trace: Trace }) {
  const { stress, best_id, ci_id } = trace.recommendation;
  if (!stress) {
    return (
      <Card>
        <CardTitle icon={<FlaskConical size={16} />} title="Stress test" />
        <p className="text-xs text-ink-400">No stress scenario was run.</p>
      </Card>
    );
  }
  const { scenario: sc, plans } = stress;
  const rows = [
    { id: best_id, label: "Recommended", color: "text-best" },
    ...(best_id === ci_id ? [] : [{ id: ci_id, label: "Current plan", color: "text-ci" }]),
  ];
  return (
    <Card>
      <CardTitle
        icon={<FlaskConical size={16} />}
        title={`Stress test: ${sc.name}`}
        hint={`Replays ${sc.years.join(" and ")} returns starting at age ${stress.start_age}, then the usual simulation.`}
      />
      {!stress.verified && (
        <div className="mb-3 flex items-start gap-2 rounded-lg border border-ci/30 bg-ci/[0.07] px-3 py-2 text-xs text-ci">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          Returns not fully verified: at least one scenario return could not be confirmed against a primary source. Treat as indicative.
        </div>
      )}
      <table className="num mb-4 w-full text-xs">
        <thead>
          <tr className="text-left text-[11px] text-ink-400">
            <th className="pb-1.5 font-sans font-medium">Asset</th>
            {sc.years.map((y) => (
              <th key={y} className="pb-1.5 font-sans font-medium">{y}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Object.entries(sc.returns).map(([k, v]) => (
            <tr key={k} className="border-t border-line/[0.04]">
              <td className="py-1 font-sans text-ink-300">{ASSET_LABEL[k] ?? k}</td>
              {v.map((r, i) => (
                <td key={i} className={r < 0 ? "py-1 text-bad" : "py-1 text-ink-100"}>{pct(r, 1)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <table className="num w-full text-xs">
        <thead>
          <tr className="text-left text-[11px] text-ink-400">
            {["Plan", "Success (95% range)", "Median", "Bad case (p10)"].map((t) => (
              <th key={t} className="pb-1.5 font-sans font-medium">{t}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const p = plans[r.id];
            if (!p) return null;
            return (
              <tr key={r.id} className="border-t border-line/[0.04]">
                <td className={`py-1.5 font-sans font-medium ${r.color}`}>{r.label}</td>
                <td className="py-1.5 text-ink-100">
                  {pct(p.success_probability, 1)} <span className="text-[11px] text-ink-500">{pct(p.success_ci[0])}-{pct(p.success_ci[1])}</span>
                </td>
                <td className="py-1.5 text-ink-200">{usd(p.median)}</td>
                <td className="py-1.5 text-ink-300">{usd(p.p10)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Card>
  );
}

function TaxRulesCard({ trace }: { trace: Trace }) {
  const { tax_rules: t, client_rates: r, state, persona } = trace.inputs;
  const brackets = t.brackets;
  return (
    <Card>
      <CardTitle
        icon={<Scale size={16} />}
        title="Tax rules applied (2026)"
        hint={`${persona.filing_status === "married_joint" ? "Married filing jointly" : "Single"} · ${state.name}. Pension playbook: IRS Rev. Proc. 2025-32, Notice 2025-67.`}
      />
      <table className="num w-full text-xs">
        <thead>
          <tr className="text-left text-[11px] text-ink-400">
            <th className="pb-1.5 font-sans font-medium">Taxable income up to</th>
            <th className="pb-1.5 font-sans font-medium">Rate</th>
          </tr>
        </thead>
        <tbody>
          {brackets.map((b) => (
            <tr key={b.rate} className="border-t border-line/[0.04]">
              <td className="py-1 text-ink-300">{b.up_to == null ? "above" : usd(b.up_to)}</td>
              <td className="py-1 text-ink-100">{pct(b.rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-ink-400">
        <span>Standard deduction</span>
        <span className="num text-right text-ink-200">{usd(t.standard_deduction)}</span>
        <span>0% / 15% LTCG up to</span>
        <span className="num text-right text-ink-200">
          {usd(t.ltcg_thresholds[0])} / {usd(t.ltcg_thresholds[1])}
        </span>
        <span>Client's rate now: ordinary / LTCG</span>
        <span className="num text-right text-ink-200">
          {pct(r.ordinary)} / {pct(r.ltcg)}
          {r.niit ? " + 3.8%" : ""}
        </span>
        <span>State rate (gains)</span>
        <span className="num text-right text-ink-200">
          {pct(r.state, 1)} ({pct(r.state_ltcg, 1)})
        </span>
        <span>401(k) limit at {persona.age}</span>
        <span className="num text-right text-ink-200">{usd(trace.inputs.deferral_limit_now)}</span>
        <span>RMDs start</span>
        <span className="num text-right text-ink-200">age {trace.meta.rmd_start_age}</span>
      </div>
    </Card>
  );
}
