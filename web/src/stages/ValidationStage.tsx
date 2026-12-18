import { CrisisTargetNote, goalGap } from "../components/GoalGap";
import { clsx } from "clsx";
import { Activity, BookOpen, CheckCircle2, FlaskConical, Gauge, History, Library, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge, Card, CardTitle, EmptyState } from "../components/ui";
import { PageFrame } from "../components/PageFrame";
import { BacktestPanel, type Backtest } from "../components/BacktestPanel";
import { fetchSources } from "../lib/api";
import { pct, usd } from "../lib/format";
import type { Trace } from "../lib/types";

/* Risk metrics, validation (spec 6) and provenance: ported from the team's earlier engine and wired to the new one. */

interface RiskPlan {
  label: string;
  risk: Record<string, number | null>;
  goal: { ruin_probability: number; ruin_probability_by_age: Record<string, number>; median_first_shortfall_age: number | null };
  sustainable_spending?: number;
}
interface StressRow {
  window: string;
  start_age: number;
  years: number;
  no_history: string[];
  within_target?: boolean;
  recommended?: { success: number; median_wealth_eval: number; median_drawdown: number };
  current?: { success: number; median_wealth_eval: number; median_drawdown: number };
}
interface Validation {
  error?: string;
  convergence?: { rows: { n_paths: number; success: number; success_se: number; median_wealth: number; p10_wealth: number;
    median_change_vs_previous?: number | null; p10_change_vs_previous?: number | null }[]; median_converged_within_0_5pct?: boolean; converged_within_0_5pct?: boolean; p10_last_change_pct?: number | null; note?: string; error?: string };
  stress_replays?: StressRow[];
  reconcile_year1?: { hand: Record<string, number>; engine: Record<string, number>; match: Record<string, boolean>; all_match: boolean; error?: string };
  model_vote?: { error?: string; rows: { model: string; gain?: number; clears_hurdle?: boolean; success_rec?: number; success_ci?: number; error?: string }[];
    share_clearing_hurdle: number; required_share: number; hurdle: number; robust: boolean };
  sensitivity?: { error?: string; base_gain: number; rows: { input: string; step: string; low: number | null; high: number | null }[]; flips_verdict: string[] };
}

const MODEL_NAME: Record<string, string> = {
  normal: "Normal", student_t: "Fat tails (t)", bootstrap: "Historical blocks", garch: "GARCH clustering",
  heston: "Changing volatility", regime: "Calm / stress regimes", merton: "Jumps", t_copula: "t-copula",
};

const RISK_ROWS: [string, string, (x: number) => string][] = [
  ["var95_historical", "Value at risk, 1 year in 20 (historical)", (x) => pct(x, 1)],
  ["var95_cornish_fisher", "Value at risk, skew/fat-tail adjusted", (x) => pct(x, 1)],
  ["cvar95", "Expected loss in the worst 1 year in 20 (CVaR)", (x) => pct(x, 1)],
  ["max_drawdown_median", "Largest fall from a peak, typical future", (x) => pct(x, 0)],
  ["max_drawdown_p10", "Largest fall from a peak, 1 future in 10", (x) => pct(x, 0)],
  ["ulcer_index_median", "Ulcer index (depth and length of falls)", (x) => x.toFixed(3)],
  ["volatility", "Volatility (yearly)", (x) => pct(x, 1)],
  ["downside_deviation", "Downside deviation", (x) => pct(x, 1)],
  ["sharpe", "Sharpe ratio (over cash)", (x) => x.toFixed(2)],
  ["sortino", "Sortino ratio", (x) => x.toFixed(2)],
];

export function ValidationStage({ trace, tab, onTab }: { trace: Trace; tab: string; onTab: (t: string) => void }) {
  const t = trace as unknown as {
    risk?: { error?: string; ruin_target: number; plans: Record<string, RiskPlan> };
    validation?: Validation;
    provenance?: Record<string, unknown>;
    backtest?: Backtest;
  };
  const [sources, setSources] = useState<Record<string, unknown> | null>(null);
  useEffect(() => {
    fetchSources().then(setSources).catch(() => setSources(null));
  }, []);
  const risk = t.risk;
  const v = t.validation ?? {};
  const fp = t.backtest?.full_period;
  const plans = risk?.plans ? Object.entries(risk.plans) : [];
  const best = trace.recommendation.best_id;
  const evalAge = Math.min(90, trace.inputs.persona.horizon_age);
  const gap = goalGap(trace);

  return (
    <PageFrame
      page="validation"
      tab={tab}
      onTab={onTab}
      description="How risky each plan is beyond one number, how the recommendation holds up in real crises, on real market history and under other market models, whether the simulation has settled, a hand check of the engine, and where every number comes from."
    >
      {tab === "risk" && plans.length === 0 && <EmptyState title="No risk measures in this run">{risk?.error ?? "The engine did not return plan-by-plan risk measures."}</EmptyState>}

      {tab === "risk" && plans.length > 0 && (
        <Card>
          <CardTitle
            icon={<Gauge size={16} />}
            title="Risk, plan by plan"
            hint="Yearly portfolio returns on the same simulated futures, after fund and advisory fees; the goal figures use the full plan (taxes, spending, income)."
          />
          <div className="overflow-x-auto">
            <table className="num w-full text-[13px]">
              <thead className="font-sans text-xs text-ink-400">
                <tr className="border-b border-line/[0.06] text-left text-ink-500">
                  <th className="py-1.5 pr-3 font-medium">Measure</th>
                  {plans.map(([id, p]) => (
                    <th key={id} className={clsx("py-1.5 pr-3 text-right font-medium", id === best && "text-best")} title={p.label}>
                      {id === best ? "Recommended" : id === trace.recommendation.ci_id ? "Today's plan" : "Runner-up"}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-line/[0.03] bg-best/5">
                  <td className="py-1.5 pr-3 font-sans text-ink-200">
                    Highest spending with a {pct(1 - (risk?.ruin_target ?? 0.1), 0)} chance it lasts
                  </td>
                  {plans.map(([id, p]) => (
                    <td key={id} className="py-1.5 pr-3 text-right text-ink-100">
                      {p.sustainable_spending != null ? `${usd(p.sustainable_spending)}/yr` : "–"}
                    </td>
                  ))}
                </tr>
                <tr className="border-b border-line/[0.03]">
                  <td className="py-1.5 pr-3 font-sans text-ink-300">Chance of running short before {trace.inputs.persona.horizon_age}</td>
                  {plans.map(([id, p]) => (
                    <td key={id} className="py-1.5 pr-3 text-right text-ink-300">{pct(p.goal.ruin_probability, 1)}</td>
                  ))}
                </tr>
                <tr className="border-b border-line/[0.03]">
                  <td className="py-1.5 pr-3 font-sans text-ink-300">… before {evalAge}</td>
                  {plans.map(([id, p]) => (
                    <td key={id} className="py-1.5 pr-3 text-right text-ink-300">{pct(p.goal.ruin_probability_by_age[String(evalAge)] ?? 0, 1)}</td>
                  ))}
                </tr>
                {(
                  [
                    ["Return a year, annualised (typical future)", (id: string) => trace.engine[id]?.annualised_return?.median],
                    ["… 1 future in 10 does worse than", (id: string) => trace.engine[id]?.annualised_return?.p10],
                    ["… 1 future in 10 does better than", (id: string) => trace.engine[id]?.annualised_return?.p90],
                    ["Average yearly return", (id: string) => trace.engine[id]?.annualised_return?.mean ?? trace.engine[id]?.expected_net_return],
                  ] as [string, (id: string) => number | undefined][]
                ).map(([label, get]) => (
                  <tr key={label} className="border-b border-line/[0.03]">
                    <td className="py-1.5 pr-3 font-sans text-ink-300">{label}</td>
                    {plans.map(([id]) => (
                      <td key={id} className="py-1.5 pr-3 text-right text-ink-300">
                        {get(id) != null ? pct(get(id)!, 2) : "–"}
                      </td>
                    ))}
                  </tr>
                ))}
                {RISK_ROWS.map(([k, label, f]) => (
                  <tr key={k} className="border-b border-line/[0.03]">
                    <td className="py-1.5 pr-3 font-sans text-ink-300">{label}</td>
                    {plans.map(([id, p]) => (
                      <td key={id} className="py-1.5 pr-3 text-right text-ink-300">
                        {p.risk[k] != null ? f(p.risk[k] as number) : "–"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {tab === "crises" && !v.stress_replays?.length && <EmptyState title="No crisis replays in this run">{v.error ?? "The validation step did not return crisis replays."}</EmptyState>}
      {tab === "crises" && v.stress_replays && v.stress_replays.length > 0 && <CrisisTargetNote trace={trace} rows={v.stress_replays} />}
      {tab === "crises" && v.stress_replays && v.stress_replays.length > 0 && (
        <Card>
          <CardTitle
            icon={<FlaskConical size={16} />}
            title="Real crises replayed"
            hint="Each crisis's actual calendar-year returns replace those years on every simulated future, from retirement and from 70. Funds without history in a window move as their forecast correlations imply."
          />
          <div className="overflow-x-auto">
            <table className="num w-full text-[13px]">
              <thead className="font-sans text-xs text-ink-400">
                <tr className="border-b border-line/[0.06] text-left text-ink-500">
                  <th className="py-1.5 pr-3 font-medium">Crisis</th>
                  <th className="py-1.5 pr-3 font-medium">From age</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Lasts: recommended</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Lasts: today's</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Fall during it (median)</th>
                  <th className="py-1.5 pr-3 font-medium">Target</th>
                  <th className="hidden py-1.5 pr-3 font-medium @4xl:table-cell">Funds without history</th>
                </tr>
              </thead>
              <tbody>
                {v.stress_replays.map((r) => (
                  <tr key={r.window + r.start_age} className="border-b border-line/[0.03]">
                    <td className="py-1.5 pr-3 font-sans text-ink-200" title={r.no_history.length ? `${r.no_history.length} funds without history in this window` : undefined}>
                      {r.window}
                    </td>
                    <td className="py-1.5 pr-3 text-ink-300">{r.start_age}</td>
                    <td className="py-1.5 pr-3 text-right text-ink-100">{pct(r.recommended?.success ?? 0, 1)}</td>
                    <td className="py-1.5 pr-3 text-right text-ink-300">{pct(r.current?.success ?? 0, 1)}</td>
                    <td className="py-1.5 pr-3 text-right text-ink-300">
                      {pct(r.recommended?.median_drawdown ?? 0, 0)} <span className="text-ink-500">/ {pct(r.current?.median_drawdown ?? 0, 0)}</span>
                    </td>
                    <td className="py-1.5 pr-3">
                      {r.within_target ? (
                        <Badge tone="good">met</Badge>
                      ) : gap ? (
                        <Badge tone={(r.recommended?.success ?? 0) > (r.current?.success ?? 0) ? "muted" : "bad"} >
                          {(r.recommended?.success ?? 0) > (r.current?.success ?? 0) ? "beats today's" : "below today's"}
                        </Badge>
                      ) : (
                        <Badge tone="bad">missed</Badge>
                      )}
                    </td>
                    <td className="hidden max-w-[260px] py-1.5 pr-3 font-sans text-[12px] text-ink-400 @4xl:table-cell" title={r.no_history.join(", ")}>
                      {r.no_history.length ? `${r.no_history.length}: ${r.no_history.slice(0, 4).join(", ")}${r.no_history.length > 4 ? "…" : ""}` : "none"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {tab === "backtest" && <BacktestPanel bt={t.backtest} />}

      {(tab === "robustness" || tab === "checks") && (
      <div className="grid gap-5 @2xl:grid-cols-2">
        {tab === "robustness" && v.model_vote && !v.model_vote.error && (
          <Card>
            <CardTitle
              icon={<Gauge size={16} />}
              title="Does it win under every market model?"
              hint={`Risk-adjusted spending gain over today's plan under each return model (same averages and volatilities, different shapes). Robust if it clears the ${pct(v.model_vote.hurdle, 0)} hurdle in ${pct(v.model_vote.required_share, 0)} of models.`}
              right={<Badge tone={v.model_vote.robust ? "good" : "warn"}>{pct(v.model_vote.share_clearing_hurdle, 0)} of models</Badge>}
            />
            <ul className="num space-y-1 text-xs">
              {v.model_vote.rows.map((r) => (
                <li key={r.model} className="flex items-center gap-3">
                  <span className="w-36 shrink-0 font-sans text-ink-300">{MODEL_NAME[r.model] ?? r.model}</span>
                  <div className="h-2 flex-1 rounded-full bg-line/[0.05]">
                    <div className={clsx("h-2 rounded-full", (r.gain ?? 0) >= v.model_vote!.hurdle ? "bg-best/70" : "bg-bad/70")}
                      style={{ width: `${Math.min(100, Math.max(2, Math.abs(r.gain ?? 0) * 200))}%` }} />
                  </div>
                  <span className="w-16 text-right text-ink-200">{r.gain != null ? `${r.gain >= 0 ? "+" : ""}${pct(r.gain, 0)}` : "error"}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
        {tab === "robustness" && v.sensitivity && !v.sensitivity.error && (
          <Card>
            <CardTitle
              icon={<Activity size={16} />}
              title="What would change the answer?"
              hint="The gain over today's plan when one input moves one realistic step down and up (others unchanged)."
              right={<Badge tone={v.sensitivity.flips_verdict.length ? "warn" : "good"}>{v.sensitivity.flips_verdict.length ? `flips: ${v.sensitivity.flips_verdict.join(", ")}` : "no single step flips it"}</Badge>}
            />
            <p className="num mb-2 text-[11px] text-ink-500">Base gain {pct(v.sensitivity.base_gain, 1)}</p>
            <ul className="num space-y-1.5 text-xs">
              {v.sensitivity.rows.map((r) => (
                <li key={r.input} className="grid grid-cols-[130px_1fr_auto] items-center gap-3">
                  <span className="font-sans text-ink-300" title={r.step}>{r.input} <span className="text-ink-500">{r.step}</span></span>
                  <div className="relative h-2 rounded-full bg-line/[0.05]">
                    {[r.low, r.high].map((x, i) => x != null && (
                      <div key={i} className={clsx("absolute top-0 h-2 rounded-full", i ? "bg-eq/70" : "bg-ci/70")}
                        style={{ left: `${Math.min(x, v.sensitivity!.base_gain) * 150 + 30}%`, width: `${Math.max(1, Math.abs(x - v.sensitivity!.base_gain) * 150)}%` }} />
                    ))}
                  </div>
                  <span className="text-ink-200">{r.low != null ? pct(r.low, 0) : "–"} / {r.high != null ? pct(r.high, 0) : "–"}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
        {tab === "checks" && v.convergence && !v.convergence.error && (
          <Card>
            <CardTitle
              icon={<Activity size={16} />}
              title="Has the simulation settled?"
              hint="The recommended plan at 500 to 4,000 futures: the change in results as the number doubles."
              right={<Badge tone={(v.convergence.median_converged_within_0_5pct ?? v.convergence.converged_within_0_5pct) ? "good" : "warn"}>{(v.convergence.median_converged_within_0_5pct ?? v.convergence.converged_within_0_5pct) ? `median within 0.5%${v.convergence.p10_last_change_pct != null ? ` · bad case ±${Math.abs(v.convergence.p10_last_change_pct).toFixed(1)}%` : ""}` : "still moving"}</Badge>}
            />
            <table className="num w-full text-[13px]">
              <thead className="font-sans text-xs text-ink-400">
                <tr className="text-left text-ink-500">
                  <th className="py-1 font-medium">Futures</th>
                  <th className="py-1 text-right font-medium">Success (± error)</th>
                  <th className="py-1 text-right font-medium">Median at {evalAge}</th>
                  <th className="py-1 text-right font-medium">Change</th>
                </tr>
              </thead>
              <tbody>
                {v.convergence.rows.map((r) => (
                  <tr key={r.n_paths} className="border-t border-line/[0.04] text-ink-300">
                    <td className="py-1">{r.n_paths.toLocaleString()}</td>
                    <td className="py-1 text-right">
                      {pct(r.success, 1)} ± {pct(r.success_se, 1)}
                    </td>
                    <td className="py-1 text-right">{usd(r.median_wealth)}</td>
                    <td className="py-1 text-right">{r.median_change_vs_previous != null ? pct(r.median_change_vs_previous, 1) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        )}
        {tab === "checks" && v.reconcile_year1 && !v.reconcile_year1.error && (
          <Card>
            <CardTitle
              icon={v.reconcile_year1.all_match ? <CheckCircle2 size={16} /> : <XCircle size={16} />}
              title="Hand check of year one"
              hint="401(k) saving and match, the RMD and fund fees worked out by independent formulas, against the engine."
              right={<Badge tone={v.reconcile_year1.all_match ? "good" : "bad"}>{v.reconcile_year1.all_match ? "matches to the dollar" : "mismatch"}</Badge>}
            />
            <ul className="num space-y-1 text-xs text-ink-300">
              {Object.entries(v.reconcile_year1.hand).map(([k, x]) => (
                <li key={k} className="flex justify-between gap-3">
                  <span className="font-sans">{k.replaceAll("_", " ")}</span>
                  <span>
                    {usd(x)}
                    {k in v.reconcile_year1!.engine && <span className="text-ink-500"> · engine {usd(v.reconcile_year1!.engine[k])}</span>}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
      )}

      {tab === "checks" && fp?.sharpe_test && (
        <Card>
          <CardTitle
            icon={<History size={16} />}
            title="History: is the difference real?"
            hint={`Block-bootstrap test of the Sharpe ratio of the recommended mix against today's, ${fp.start} to ${fp.end}, after fees, taxes and switching costs.`}
            right={<Badge tone={fp.sharpe_test.significant_at_10pct ? "warn" : "muted"}>{fp.sharpe_test.significant_at_10pct ? "significant" : "not significant"}</Badge>}
          />
          <p className="text-xs leading-relaxed text-ink-300">
            Sharpe ratio {fp.sharpe_test.sharpe_recommended.toFixed(2)} for the recommended mix against {fp.sharpe_test.sharpe_current.toFixed(2)} for
            today's portfolio over {fp.sharpe_test.months} months (difference {fp.sharpe_test.difference >= 0 ? "+" : ""}
            {fp.sharpe_test.difference.toFixed(2)}, 90% range {fp.sharpe_test.ci90[0].toFixed(2)} to {fp.sharpe_test.ci90[1].toFixed(2)}, p ={" "}
            {fp.sharpe_test.p_value.toFixed(3)}).{" "}
            {fp.sharpe_test.significant_at_10pct
              ? fp.sharpe_test.difference < 0
                ? "History favours today's portfolio, and the gap is unlikely to be luck. The recommendation rests on forward-looking forecasts that differ from this period."
                : "History also favours the recommended mix."
              : "Over this period the two cannot be told apart."}
          </p>
        </Card>
      )}

      {tab === "sources" && (
      <div className="grid gap-5 @6xl:grid-cols-2">
      <Card>
        <CardTitle icon={<BookOpen size={16} />} title="What this run used" hint="Forecasts, market model and its parameters, model assumptions and history." />
        <pre className="max-h-[520px] overflow-auto rounded-lg bg-ink-850 p-3 text-[11px] leading-relaxed text-ink-300">
          {JSON.stringify(t.provenance ?? {}, null, 2)}
        </pre>
      </Card>

      <Card>
        <CardTitle icon={<Library size={16} />} title="Every source" hint="The data snapshot, official tables, model assumptions, forecast firms, price histories and the decision register (GET /api/data/sources)." />
        {sources ? <SourcesView s={sources} /> : <p className="text-xs text-ink-500">Loading…</p>}
      </Card>
      </div>
      )}
    </PageFrame>
  );
}

function SourcesView({ s }: { s: Record<string, unknown> }) {
  const cma = s.cma as { source?: { name?: string; url?: string; as_of?: string }; firms?: { firm: string; name?: string; url?: string; as_of?: string; horizon?: string }[] } | undefined;
  const assumptions = ((s.assumptions as { assumptions?: unknown })?.assumptions ?? []) as { id: string; value: unknown; rationale?: string }[];
  const manifest = ((s.manifest as { series?: unknown })?.series ?? []) as Record<string, unknown>[];
  const reg = ((s.decision_register as { decisions?: unknown })?.decisions ?? []) as { status: string }[];
  return (
    <div className="space-y-4 text-xs text-ink-300">
      {cma?.firms && (
        <div>
          <div className="label mb-1">Capital market assumptions ({cma.firms.length} firms + J.P. Morgan matrix)</div>
          <ul className="space-y-0.5">
            {cma.firms.map((f) => (
              <li key={f.firm}>
                {f.url ? (
                  <a className="text-eq hover:underline" href={f.url} target="_blank" rel="noreferrer">
                    {f.firm}
                  </a>
                ) : (
                  f.firm
                )}{" "}
                <span className="text-ink-500">
                  · {f.name} · as of {f.as_of} · {f.horizon}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {assumptions.length > 0 && (
        <div>
          <div className="label mb-1">Model assumptions ({assumptions.length})</div>
          <div className="max-h-64 overflow-auto">
            <table className="w-full text-[13px]">
              <tbody>
                {assumptions.map((a) => (
                  <tr key={a.id} className="border-b border-line/[0.03] align-top">
                    <td className="py-1 pr-3 font-mono text-ink-200">{a.id}</td>
                    <td className="num py-1 pr-3 text-ink-200">{JSON.stringify(a.value)}</td>
                    <td className="py-1 text-ink-500">{a.rationale}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {manifest.length > 0 && (
        <div>
          <div className="label mb-1">Data snapshot ({manifest.length} series)</div>
          <div className="max-h-56 overflow-auto">
            <table className="w-full text-[13px]">
              <tbody>
                {manifest.slice(0, 400).map((r, i) => (
                  <tr key={i} className="border-b border-line/[0.03]">
                    <td className="py-0.5 pr-3 font-mono text-ink-200">{String(r.series_id ?? "")}</td>
                    <td className="py-0.5 pr-3">{String(r.source_name ?? "")}</td>
                    <td className="py-0.5 pr-3 text-ink-500">{String(r.as_of ?? "")}</td>
                    <td className="py-0.5 text-ink-500">{String(r.licence_note ?? "")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {reg.length > 0 && (
        <p>
          Decision register: {reg.length} financial decisions, {reg.filter((d) => d.status === "input").length} waiting for the
          finance team (docs/decision_register.json).
        </p>
      )}
    </div>
  );
}
