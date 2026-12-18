import { GoalGapCallout } from "../components/GoalGap";
import { annualReturn } from "../lib/returns";
import { clsx } from "clsx";
import { useEffect, useMemo } from "react";
import { motion } from "motion/react";
import { AlertTriangle, Crown, Filter, ListOrdered, Scale, Target } from "lucide-react";
import {
  CartesianGrid,
  Cell,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { TooltipBox } from "../components/ChartTooltip";
import { PlanPicker } from "../components/CandidateStrip";
import { PageFrame } from "../components/PageFrame";
import { Pager, usePaged } from "../components/Pager";
import { VerdictPanel } from "../components/VerdictPanel";
import { AllocationBar, Badge, Callout, Card, CardTitle } from "../components/ui";
import { C } from "../lib/colors";
import { pct, policyTag, usd } from "../lib/format";
import { planName } from "../lib/plan";
import type { RuleId, Trace } from "../lib/types";

export function EvaluatorStage({
  trace,
  selected,
  onSelect,
  tab,
  onTab,
}: {
  trace: Trace;
  selected: string;
  onSelect: (id: string) => void;
  tab: string;
  onTab: (t: string) => void;
}) {
  const { persona } = trace.inputs;
  const { checks, ranking, fallback, objective } = trace.evaluator;
  const h = String(persona.horizon_age);
  const cands = trace.optimizer.candidates;
  const best = trace.recommendation.best_id;
  const order = trace.meta.product_order;
  const conf = (
    trace.evaluator as unknown as {
      confirmation?: {
        error?: string;
        text?: string;
        confirmed?: boolean;
        winner_p10_in_sample?: number;
        winner_p10?: number;
        ci_p10?: number;
        plans?: number;
        n_paths?: number;
        seed?: number;
      };
    }
  ).confirmation;

  const rule = (id: string, r: RuleId) => checks[id].rules.find((x) => x.rule === r)!;
  const rv0 = (id: string, r: RuleId) => checks[id].rules.find((x) => x.rule === r);
  const { metric, n_tied, tie_rule } = trace.evaluator;
  const pv = (x: number) => pct(x, 1).replace(/\.0%$/, "%");
  const fmtRule = (r: (typeof trace.evaluator.rules)[number]) =>
    Array.isArray(r.threshold) ? `${r.label}: ${pct(r.threshold[0])}–${pct(r.threshold[1])}` : `${r.label} ${r.op === "<=" ? "≤" : "≥"} ${pv(r.threshold)}`;
  // Funnel: total plans -> each limit in turn -> pass all limits -> tied with best -> chosen.
  const funnel: { label: string; n: number; color: string }[] = [{ label: "All plans (mixes × choices)", n: cands.length, color: C.muted }];
  let alive = cands;
  const funnelColors = C.funnel;
  trace.evaluator.rules.forEach((r, i) => {
    alive = alive.filter((c) => rule(c.id, r.rule).pass);
    funnel.push({ label: `then ${fmtRule(r)}`, n: alive.length, color: funnelColors[i % funnelColors.length] });
  });
  const nTied = cands.filter((c) => checks[c.id].tied_with_best).length;
  const nFeasible = cands.filter((c) => checks[c.id].feasible).length;
  if (!fallback && nFeasible < alive.length)
    funnel.push({ label: "then not less safe than today's plan (and glide paths end in range)", n: nFeasible, color: C.funnel[(trace.evaluator.rules.length) % C.funnel.length] });
  funnel.push({ label: "Pass every limit", n: fallback ? alive.length : nFeasible, color: C.soft });
  funnel.push({ label: fallback ? "No plan passes: fallback ranking" : "Tied with the best (within Monte Carlo noise)", n: nTied, color: C.eq });
  funnel.push({ label: "Chosen", n: 1, color: C.best });

  const points = cands.map((c) => ({
    id: c.id,
    label: planName(trace, c.id),
    vol: trace.engine[c.id].volatility,
    success: trace.engine[c.id].success_probability,
    median: trace.engine[c.id].median_at[h],
    feasible: checks[c.id].feasible,
    isCi: c.is_ci,
  }));
  const yMin = Math.max(0, Math.floor((Math.min(persona.min_success_probability, ...points.map((p) => p.success)) - 0.05) * 20) / 20);
  const maxVolAxis = Math.max(persona.max_volatility * 1.3, ...points.map((p) => p.vol)) * 1.05;
  const pointColor = (p: (typeof points)[number]) => (p.id === best ? C.best : p.isCi ? C.ci : p.feasible ? C.soft : C.bad);

  const rankedList = ranking.map((id) => cands.find((c) => c.id === id)!);
  const rejected = fallback ? [] : cands.filter((c) => !checks[c.id].feasible);
  // Decision table: ranked plans first (best at top), then rejected ones.
  const tableOrder = useMemo(() => [...cands].sort((a, b) => (checks[a.id].rank ?? 1e6) - (checks[b.id].rank ?? 1e6)), [cands, checks]);
  // Long lists come a page at a time; picking a plan elsewhere (chart, plan picker) turns to its page.
  const table = usePaged(tableOrder, { size: 50, id: "plans", sizes: [25, 50, 100] });
  const ranked = usePaged(rankedList, { size: 15, id: "ranked", sizes: [15, 30, 60] });
  const rej = usePaged(rejected, { size: 10 });
  const { setPage: setTablePage, pageSize: tableSize } = table;
  useEffect(() => {
    const i = tableOrder.findIndex((c) => c.id === selected);
    if (i >= 0) setTablePage(Math.floor(i / tableSize));
  }, [selected, tableOrder, tableSize, setTablePage]);
  const maxMedian = Math.max(1, ...cands.map((c) => trace.engine[c.id].p10_at[h]));
  const feasibleN = cands.filter((c) => checks[c.id].feasible).length;

  const limitsCard = (
    <Card>
      <CardTitle icon={<Scale size={16} />} title="Limits and tie rule" hint="The rules each plan is tested against, and how close results are treated as equal." />
      <ul className="space-y-1.5">
        {trace.evaluator.rules.map((r) => (
          <li key={r.rule} className="flex items-center justify-between gap-3 rounded-lg border border-line/[0.06] px-3 py-2 text-[13px]">
            <span className="text-ink-300">{r.label}</span>
            <span className="num text-ink-100">{Array.isArray(r.threshold) ? `${pct(r.threshold[0])} to ${pct(r.threshold[1])}` : `${r.op === "<=" ? "≤" : "≥"} ${pv(r.threshold)}`}</span>
          </li>
        ))}
      </ul>
      <div className="mt-4 space-y-2.5 text-[13px] leading-relaxed text-ink-300">
        <details className="rounded-lg border border-line/[0.06] px-3 py-2">
          <summary className="cursor-pointer text-[13px] font-medium text-ink-200">The engine's rule, word for word</summary>
          <p className="mt-2 text-xs leading-relaxed text-ink-400">{objective}</p>
        </details>
        <p>
          <span className="font-medium text-ink-100">Ranked by: </span>
          {metric === "ce_spending"
            ? `risk-adjusted spending: the certainty-equivalent yearly spending (risk aversion ${(tie_rule as unknown as { crra?: number }).crra ?? 3}), counting spending paid to ${(persona as unknown as { evaluation_age?: number }).evaluation_age ?? 90} and the wealth left then. The same yardstick decides keep-or-switch.`
            : metric === "p10_wealth"
              ? `bad-case wealth, meaning the ${Math.round(tie_rule.quantile * 100)}th percentile of after-tax wealth at age ${Math.min(90, persona.horizon_age)} (1 future in 10 ends lower).`
              : `chance spending is met to ${persona.horizon_age}, because no plan has positive bad-case wealth.`}
        </p>
        <p>
          <span className="font-medium text-ink-100">Tie rule: </span>
          simulations are noisy, so a plan is tied with the leader when the {Math.round(tie_rule.band * 100)}% band of their difference, from {tie_rule.bootstrap} resamples of the
          same futures, includes zero.{" "}
          {(tie_rule as unknown as { tie_break?: string }).tie_break === "switching_cost"
            ? "Among tied plans the cheapest to switch wins."
            : "The leader wins: switching costs are already inside every plan's results."}{" "}
          <span className="font-medium text-eq">
            {n_tied} plan{n_tied === 1 ? " is" : "s are"} tied.
          </span>
        </p>
      </div>
    </Card>
  );

  return (
    <PageFrame
      page="evaluator"
      tab={tab}
      onTab={onTab}
      tabExtras={{ table: { count: cands.length.toLocaleString() } }}
      description={
        <>
          Every plan must first pass the client's hard limits; plans that fail are rejected however much money they make. Survivors are ranked by one yardstick, and plans too close to call are treated as tied.
        </>
      }
      toolbar={tab === "ranking" || tab === "table" ? <PlanPicker trace={trace} selected={selected} onSelect={onSelect} /> : undefined}
    >
      {fallback && (
        <Callout tone="warn" icon={<AlertTriangle size={18} />} title="No plan passes every limit">
          The evaluator falls back to ranking all plans by the chance spending is met to {h}, then by bad-case wealth, and flags it to the advisor. This client's goals likely need lower
          spending, later retirement, or a looser limit.
        </Callout>
      )}

      {tab === "verdict" && (
        <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
          <div className="min-w-0 space-y-5">
            <GoalGapCallout trace={trace} compact />
            <VerdictPanel trace={trace} />
            {conf && !conf.error && conf.text && (
              <Card>
                <CardTitle
                  icon={<Target size={16} />}
                  title="Checked on fresh futures"
                  hint="The winner was picked on one set of simulated futures. Re-scoring it on an independent set shows whether its lead was luck on those paths."
                  right={<Badge tone={conf.confirmed ? "good" : "warn"}>{conf.confirmed ? "confirmed" : "not confirmed"}</Badge>}
                />
                <p className="text-[13px] leading-relaxed text-ink-300">{conf.text}</p>
                <div className="num mt-3 grid gap-2 text-xs sm:grid-cols-3">
                  <div className="inset px-3 py-2">
                    <div className="font-sans text-ink-400">Winner, bad case</div>
                    <div className="text-ink-100">
                      {usd(conf.winner_p10_in_sample ?? 0)} → {usd(conf.winner_p10 ?? 0)}
                    </div>
                  </div>
                  <div className="inset px-3 py-2">
                    <div className="font-sans text-ink-400">Today's plan, fresh</div>
                    <div className="text-ink-100">{usd(conf.ci_p10 ?? 0)}</div>
                  </div>
                  <div className="inset px-3 py-2">
                    <div className="font-sans text-ink-400">Re-simulated</div>
                    <div className="text-ink-100">
                      {conf.plans} plans · {conf.n_paths?.toLocaleString()} futures
                    </div>
                  </div>
                </div>
              </Card>
            )}
          </div>
          {limitsCard}
        </div>
      )}

      {tab === "funnel" && (
        <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
          <Card>
            <CardTitle
              icon={<Filter size={16} />}
              title="Filtering funnel"
              hint="How many plans survive each limit in turn, then how many are statistically tied with the best."
              right={<Badge tone={feasibleN ? "good" : "bad"}>{feasibleN.toLocaleString()} pass every limit</Badge>}
            />
            <div className="space-y-2.5">
              {funnel.map((row, i) => (
                <div key={row.label} className="grid grid-cols-[minmax(150px,280px)_minmax(0,1fr)_48px] items-center gap-3 sm:gap-4">
                  <span className="text-[13px] text-ink-300">{row.label}</span>
                  <div className="h-7 rounded-md bg-ink-850">
                    <motion.div
                      initial={{ width: 0 }}
                      animate={{ width: `${Math.max(row.n ? 2 : 0, (row.n / cands.length) * 100)}%` }}
                      transition={{ delay: 0.1 + i * 0.08, duration: 0.5, ease: "easeOut" }}
                      className="h-full rounded-md"
                      style={{ background: row.color }}
                    />
                  </div>
                  <span className={clsx("num text-right text-sm font-semibold", row.n === 0 ? "text-bad" : "text-ink-100")}>{row.n.toLocaleString()}</span>
                </div>
              ))}
            </div>
          </Card>
          {limitsCard}
        </div>
      )}

      {tab === "ranking" && (
        <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
          <Card>
            <CardTitle
              icon={<Target size={16} />}
              title="Risk vs. chance of success"
              hint="Green zone = passes both limits. Bubble size = median wealth at the horizon. Click a point to inspect that plan."
            />
            <ResponsiveContainer width="100%" height={420}>
              <ScatterChart margin={{ top: 10, right: 16, left: 0, bottom: 10 }}>
                <CartesianGrid stroke={C.grid} />
                <ReferenceArea x1={0} x2={persona.max_volatility} y1={persona.min_success_probability} y2={1} fill={C.best} fillOpacity={0.07} stroke={C.best} strokeOpacity={0.3} strokeDasharray="4 4" />
                <ReferenceLine x={persona.max_volatility} stroke={C.eq} strokeDasharray="4 4" strokeOpacity={0.6} />
                <ReferenceLine y={persona.min_success_probability} stroke={C.best} strokeDasharray="4 4" strokeOpacity={0.6} />
                <XAxis
                  type="number"
                  dataKey="vol"
                  domain={[0, maxVolAxis]}
                  tickFormatter={(v) => pct(v)}
                  stroke={C.axis}
                  tick={{ fill: C.axis, fontSize: 11 }}
                  tickLine={false}
                  label={{ value: "Volatility (risk) →", fill: C.axis, fontSize: 11, position: "insideBottomRight", dy: 10 }}
                />
                <YAxis type="number" dataKey="success" domain={[yMin, 1]} allowDataOverflow tickFormatter={(v) => pct(v)} stroke={C.axis} tick={{ fill: C.axis, fontSize: 11 }} tickLine={false} width={44} />
                <ZAxis type="number" dataKey="median" range={[50, 420]} />
                <Tooltip
                  cursor={false}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null;
                    const p = payload[0].payload as (typeof points)[number];
                    return (
                      <TooltipBox
                        title={p.label}
                        rows={[
                          { label: "Volatility", value: pct(p.vol, 1) },
                          { label: `Spending met to ${h}`, value: pct(p.success) },
                          { label: `After-tax median at ${h}`, value: usd(p.median) },
                          { label: "Status", value: p.feasible ? "passes" : "rejected", color: p.feasible ? C.best : C.bad },
                        ]}
                      />
                    );
                  }}
                />
                <Scatter data={points} onClick={(d) => onSelect((d as unknown as { id: string }).id)} cursor="pointer" isAnimationActive={false}>
                  {points.map((p) => (
                    <Cell
                      key={p.id}
                      fill={pointColor(p)}
                      fillOpacity={p.id === selected ? 0.95 : 0.5}
                      stroke={p.id === selected ? C.strong : pointColor(p)}
                      strokeWidth={p.id === selected ? 2 : 1}
                    />
                  ))}
                </Scatter>
              </ScatterChart>
            </ResponsiveContainer>
          </Card>

          <Card>
            <CardTitle
              icon={<ListOrdered size={16} />}
              title={fallback ? "Fallback ranking" : "Ranking of surviving plans"}
              hint={
                fallback
                  ? `By chance spending is met to ${h}, then bad-case wealth.`
                  : metric === "ce_spending"
                    ? "Tied plans first, then by risk-adjusted spending. Bar: bad-case wealth."
                    : metric === "p10_wealth"
                      ? `Tied plans first (least volatile first), then by bad-case wealth at ${h}.`
                      : `Tied plans first, then by chance spending is met to ${h}.`
              }
            />
            <div className="space-y-1">
              {(ranked.pageItems ?? []).map((c, j) => {
                const i = ranked.page * ranked.pageSize + j;
                const e = trace.engine[c.id];
                const chk = checks[c.id];
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => onSelect(c.id)}
                    className={clsx("w-full rounded-lg border px-3 py-2 text-left transition-colors", c.id === selected ? "border-accent/50 bg-accent/[0.07]" : "border-transparent hover:bg-line/[0.04]")}
                  >
                    <div className="flex items-center gap-3">
                      <span className={clsx("num grid h-6 w-6 shrink-0 place-items-center rounded-md text-[11px] font-bold", i === 0 ? "bg-best text-ink-900" : "bg-ink-700 text-ink-300")}>
                        {i === 0 ? <Crown size={12} /> : chk.rank}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2 text-[13px]">
                          <span className={clsx("truncate font-medium", c.is_ci ? "text-ci" : "text-ink-100")}>
                            {planName(trace, c.id)}
                            <span className="ml-1.5 font-normal text-ink-400">{policyTag(c.policy)}</span>
                            {chk.tied_with_best && <span className="ml-1.5 rounded bg-eq/15 px-1 text-[10px] font-medium text-eq">tied</span>}
                          </span>
                          <span className="num shrink-0 text-xs text-ink-300">
                            {usd(e.p10_at[h])} · {pct(e.success_probability)}
                          </span>
                        </div>
                        <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-ink-700">
                          <div
                            className={clsx("h-full rounded-full", i === 0 ? "bg-best" : chk.feasible ? "bg-eq/70" : "bg-bad/60")}
                            style={{ width: `${(Math.max(0, e.p10_at[h]) / maxMedian) * 100}%` }}
                          />
                        </div>
                      </div>
                    </div>
                  </button>
                );
              })}
              <Pager page={ranked.page} pageSize={ranked.pageSize} total={ranked.total} onPage={ranked.setPage} onPageSize={ranked.setPageSize} sizes={[15, 30, 60]} noun="ranked plans" />
              {rejected.length > 0 && (
                <div className="pt-3">
                  <div className="label mb-1.5 px-1">Rejected ({rejected.length.toLocaleString()})</div>
                  {(rej.pageItems ?? []).map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => onSelect(c.id)}
                      className="flex w-full items-start justify-between gap-2 rounded-lg px-3 py-1.5 text-left text-xs opacity-80 hover:bg-line/[0.04] hover:opacity-100"
                    >
                      <span className="text-ink-300 line-through decoration-bad/60">{planName(trace, c.id)}</span>
                      <span className="text-right text-bad">{checks[c.id].reasons.join(" · ")}</span>
                    </button>
                  ))}
                  <Pager page={rej.page} pageSize={rej.pageSize} total={rej.total} onPage={rej.setPage} noun="rejected plans" />
                </div>
              )}
            </div>
          </Card>
        </div>
      )}

      {tab === "table" && (
        <Card>
          <CardTitle
            title="Full decision table"
            hint={`All ${cands.length.toLocaleString()} plans, best first. Bad-case wealth = 10th percentile after tax at age ${persona.horizon_age}. Gap = how far below the best plan, ± the Monte Carlo standard error (tied = the ${Math.round(tie_rule.band * 100)}% band of its difference from the best plan, over ${tie_rule.bootstrap} resamples, includes zero). ⚠ = playbook warning (hover).`}
          />
          <div className="overflow-x-auto rounded-lg border border-line/[0.07]">
            <table className="num w-full min-w-[760px] text-xs">
              <thead>
                <tr className="sticky top-0 z-10 bg-ink-850 text-left text-ink-400">
                  {(
                    [
                      ["Rank"],
                      ["Plan"],
                      ["Mix", true],
                      ["Return / yr"],
                      ["Volatility"],
                      ["Success (95% range)"],
                      [`Bad case at ${h}`],
                      [`Median at ${h}`, true],
                      [metric === "p10_wealth" ? "Gap to best ± SE" : "Tied with best"],
                      ["Limits"],
                      ["Equity", true],
                    ] as [string, boolean?][]
                  ).map(([t, wide], i) => (
                    <th key={t + i} className={clsx("whitespace-nowrap px-2.5 py-2 font-sans font-medium", wide && "hidden @5xl:table-cell")}>
                      {t}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(table.pageItems ?? []).map((c) => {
                  const e = trace.engine[c.id];
                  const chk = checks[c.id];
                  const rv = rule(c.id, "volatility");
                  const rs = rule(c.id, "success");
                  const failing = chk.rules.filter((r) => !r.pass).map((r) => r.rule);
                  return (
                    <tr
                      key={c.id}
                      onClick={() => onSelect(c.id)}
                      className={clsx("cursor-pointer border-t border-line/[0.05] transition-colors hover:bg-line/[0.03]", c.id === selected && "bg-accent/[0.07]")}
                    >
                      <td className="px-2.5 py-2">
                        {c.id === best ? <Badge tone="good">best</Badge> : chk.rank ? <span className="text-ink-300">#{chk.rank}</span> : <span className="text-bad">out</span>}
                      </td>
                      <td
                        className={clsx("max-w-[240px] truncate px-2.5 py-2 font-sans font-medium", c.is_ci ? "text-ci" : "text-ink-200")}
                        title={c.label + "\n" + c.policy.text.join(" · ")}
                      >
                        {planName(trace, c.id)}
                        <span className="ml-1.5 font-normal text-ink-500">{policyTag(c.policy)}</span>
                        {chk.warnings.length > 0 && (
                          <span className="ml-1 text-ci" title={chk.warnings.join("\n")}>
                            ⚠
                          </span>
                        )}
                      </td>
                      <td className="hidden w-24 px-2.5 @5xl:table-cell">
                        <AllocationBar weights={c.weights} order={order} height={6} />
                      </td>
                      <td className="px-2.5 text-ink-200" title={e.annualised_return ? "Annualised return in the typical future, after fees, before tax" : "Average yearly return after fund fees"}>
                        {pct(annualReturn(e).value, 1)}
                      </td>
                      <td className="px-2.5">
                        <Badge tone={rv.pass ? "good" : "bad"}>{pct(rv.value, 1)}</Badge>
                      </td>
                      <td className="whitespace-nowrap px-2.5">
                        <Badge tone={rs.pass ? "good" : "bad"}>{pct(rs.value, 1)}</Badge>
                        <span className="ml-1.5 text-[11px] text-ink-500">
                          {pct(e.success_ci[0])}–{pct(e.success_ci[1])}
                        </span>
                      </td>
                      <td className="px-2.5 text-ink-100">{usd(e.p10_at[h])}</td>
                      <td className="hidden px-2.5 text-ink-300 @5xl:table-cell">{usd(e.median_at[h])}</td>
                      <td className="px-2.5 text-ink-300">
                        {chk.tied_with_best && <span className="mr-1.5 rounded bg-eq/15 px-1.5 py-0.5 font-sans text-[11px] font-medium text-eq">tied</span>}
                        {metric === "p10_wealth" && chk.gap_se != null && chk.objective != null && checks[best].objective != null
                          ? `${usd(checks[best].objective! - chk.objective)} ± ${usd(chk.gap_se)}`
                          : ""}
                      </td>
                      <td className={clsx("px-2.5 font-sans text-[11px]", failing.length ? "text-bad" : "text-ink-500")}>{failing.length ? `fails ${failing.join(", ")}` : "pass"}</td>
                      <td className="hidden px-2.5 text-ink-500 @5xl:table-cell">{rv0(c.id, "equity") ? pct(rv0(c.id, "equity")!.value) : ""}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pager page={table.page} pageSize={table.pageSize} total={table.total} onPage={table.setPage} onPageSize={table.setPageSize} sizes={[25, 50, 100]} noun="plans" />
        </Card>
      )}
    </PageFrame>
  );
}
