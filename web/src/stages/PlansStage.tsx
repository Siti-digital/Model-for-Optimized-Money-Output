import { AlertTriangle, Landmark, Layers, LineChart as LineIcon } from "lucide-react";
import { motion } from "motion/react";
import {
  CartesianGrid,
  ComposedChart,
  Line,
  LabelList,
  ReferenceArea,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { TooltipBox } from "../components/ChartTooltip";
import { LocationCard } from "../components/LocationCard";
import { PageFrame } from "../components/PageFrame";
import { ScenarioCard } from "../components/ScenarioCard";
import { Step3Card } from "../components/Step3Card";
import { RetirementChoices } from "../components/RetirementChoices";
import { AllocationBar, Badge, Card, CardTitle, Stat } from "../components/ui";
import { C } from "../lib/colors";
import { pct } from "../lib/format";
import type { Trace } from "../lib/types";
import { mixName } from "../lib/plan";

interface Dot {
  name: string;
  vol: number;
  er: number;
  ci?: boolean;
  kind?: string;
}

export function PlansStage({ trace, selected, onSelect, tab, onTab }: { trace: Trace; selected: string; onSelect: (id: string) => void; tab: string; onTab: (t: string) => void }) {
  const order = trace.meta.product_order;
  const { method, mixes, frontier, n_policies, candidates, step } = trace.optimizer;
  const ciId = trace.recommendation.ci_id;
  const ciEng = trace.engine[ciId];
  const { persona, risk_profile: rp } = trace.inputs;
  const nMixes = mixes.length;
  const bestMix = candidates.find((c) => c.id === trace.recommendation.best_id)?.mix_id;
  const selMix = candidates.find((c) => c.id === selected)?.mix_id;

  const mixDot = (m: (typeof mixes)[number]): Dot | null => {
    if (m.is_ci) return { name: "Current", vol: ciEng.volatility, er: ciEng.expected_net_return, ci: true };
    const ext = m as unknown as { candidate_id?: string; type?: string };
    return m.point
      ? { name: ext.candidate_id ?? m.id.toUpperCase(), vol: m.point.volatility, er: m.point.expected_return, kind: ext.type }
      : null;
  };
  const dots = mixes.map(mixDot).filter((d): d is Dot => !!d);
  const mixDots = dots.filter((d) => !d.ci && d.kind !== "transition");
  const transDots = dots.filter((d) => d.kind === "transition");
  const ciDot = dots.find((d) => d.ci);
  const curve = frontier?.curve.map((p) => ({ vol: p.volatility, er: p.expected_return })) ?? [];
  const allVol = [...curve.map((p) => p.vol), ...dots.map((d) => d.vol)];
  const allEr = [...curve.map((p) => p.er), ...dots.map((d) => d.er)];
  const xLo = Math.max(0, Math.min(...allVol) - 0.01);
  const xHi = Math.max(...allVol, frontier?.band[1] ?? 0) + 0.01;
  const yLo = Math.min(...allEr) - 0.004;
  const yHi = Math.max(...allEr) + 0.004;

  const lever = (label: string, vals: string[]) => (
    <div className="rounded-xl border border-line/[0.05] bg-ink-850/60 p-3">
      <div className="label mb-2">{label}</div>
      <div className="flex flex-wrap gap-1.5">
        {vals.map((v) => (
          <Badge key={v} tone="accent">
            {v}
          </Badge>
        ))}
      </div>
    </div>
  );

  const chart =
    method === "frontier" && frontier ? (
      <ResponsiveContainer width="100%" height={400}>
        <ComposedChart margin={{ top: 16, right: 24, left: 4, bottom: 18 }}>
          <CartesianGrid stroke={C.grid} />
          <ReferenceArea
            x1={frontier.band[0]}
            x2={frontier.band[1]}
            fill={C.best}
            fillOpacity={0.07}
            stroke={C.best}
            strokeOpacity={0.3}
            strokeDasharray="4 4"
            label={{ value: "client's risk band", fill: C.best, fontSize: 11, position: "insideTopLeft" }}
          />
          <XAxis
            type="number"
            dataKey="vol"
            domain={[xLo, xHi]}
            tickFormatter={(v) => pct(v, 1)}
            stroke={C.axis}
            tick={{ fill: C.axis, fontSize: 11 }}
            tickLine={false}
            allowDataOverflow
            label={{ value: "Volatility →", fill: C.axis, fontSize: 11, position: "insideBottomRight", dy: 14 }}
          />
          <YAxis type="number" dataKey="er" domain={[yLo, yHi]} tickFormatter={(v) => pct(v, 1)} stroke={C.axis} tick={{ fill: C.axis, fontSize: 11 }} tickLine={false} width={48} allowDataOverflow />
          <Tooltip
            cursor={false}
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null;
              const p = payload[0].payload as Dot;
              return (
                <TooltipBox
                  title={p.name ?? "Frontier"}
                  rows={[
                    { label: "Volatility", value: pct(p.vol, 2) },
                    { label: "Expected return (net)", value: pct(p.er, 2) },
                  ]}
                />
              );
            }}
          />
          <Line data={curve} dataKey="er" stroke={C.eq} strokeWidth={2} dot={false} isAnimationActive={false} activeDot={false} />
          <Scatter data={mixDots} fill={C.bd} isAnimationActive={false}>
            <LabelList dataKey="name" position="top" fill={C.label} fontSize={11} />
          </Scatter>
          {transDots.length > 0 && (
            <Scatter data={transDots} fill={C.best} shape="triangle" isAnimationActive={false}>
              <LabelList dataKey="name" position="right" fill={C.best} fontSize={10} />
            </Scatter>
          )}
          {ciDot && (
            <Scatter data={[ciDot]} fill={C.ci} shape="diamond" isAnimationActive={false}>
              <LabelList dataKey="name" position="bottom" fill={C.ci} fontSize={11} />
            </Scatter>
          )}
        </ComposedChart>
      </ResponsiveContainer>
    ) : (
      <div className="inset p-4 text-[13px] leading-relaxed text-ink-300">
        Grid method: mixes come from stepping every product by {pct(step ?? 0.1)} (with commodity sleeves) and keeping those that fit the profile, so there is no frontier curve
        to draw. Choose the efficient frontier in Run settings to see the curve. The grid is kept for comparison.
      </div>
    );

  return (
    <PageFrame
      page="plans"
      tab={tab}
      onTab={onTab}
      tabExtras={{ mixes: { count: nMixes }, choices: { count: n_policies } }}
      description={
        <>
          The engine builds a handful of investment mixes that earn the most return for each level of risk inside the client's {rp.name.toLowerCase()} profile, then pairs every
          mix, and today's portfolio, with every retirement choice. That gives {candidates.length.toLocaleString()} plans for the simulation.
        </>
      }
    >
      <div className="grid grid-cols-2 gap-3 @2xl:grid-cols-4">
        <Stat label="Mixes (incl. today's)" value={nMixes} sub={method === "frontier" ? "efficient frontier + house models" : `grid, step ${pct(step ?? 0.1)}`} />
        <Stat label="Retirement choices" value={n_policies} sub="combinations per mix" />
        <Stat label="Plans to simulate" value={candidates.length.toLocaleString()} sub={`${nMixes} × ${n_policies}`} tone="good" />
        <Stat label="Volatility band" value={`${pct(rp.volatility_band[0], 1)}–${pct(rp.volatility_band[1], 1)}`} sub={`${rp.name} · cap ${pct(persona.max_volatility, 1)}`} />
      </div>

      {tab === "frontier" && (
        <div className="grid gap-5 @4xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
          <Card>
            <CardTitle
              icon={<LineIcon size={16} />}
              title="Efficient frontier"
              hint="Expected return after fees against volatility. The line is the best return available at each risk level; dots are the mixes tested."
            />
            {chart}
            {method === "frontier" && (
              <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-ink-400">
                <span className="flex items-center gap-1.5">
                  <span className="h-0.5 w-4 bg-eq" /> frontier
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-bd" /> tested mix
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rotate-45 bg-ci" /> today's portfolio
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="text-best">▲</span> transition-aware mix
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2.5 w-3 rounded-sm bg-best/20 ring-1 ring-best/40" /> client's volatility band
                </span>
              </div>
            )}
          </Card>
          <PolicyApplied trace={trace} />
        </div>
      )}

      {tab === "mixes" && (
        <Card>
          <CardTitle icon={<Layers size={16} />} title={`The ${nMixes} mixes`} hint="Each mix is paired with every retirement choice. Click one to select it; the Simulation pages then show its plan." />
          <div className="grid gap-3 @xl:grid-cols-2 @4xl:grid-cols-3">
            {mixes.map((m, i) => {
              const d = mixDot(m);
              const plan = candidates.find((c) => c.mix_id === m.id)!;
              const active = m.id === (selMix ?? "");
              return (
                <motion.button
                  key={m.id}
                  type="button"
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: Math.min(i, 12) * 0.03 }}
                  onClick={() => onSelect(plan.id)}
                  aria-pressed={active}
                  className={`flex flex-col rounded-lg border p-3 text-left transition-colors ${active ? "border-accent/60 bg-accent/[0.06]" : "border-line/[0.08] bg-ink-850 hover:border-line/20"}`}
                >
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <span className={`truncate text-[13px] font-semibold ${m.is_ci ? "text-ci" : "text-ink-100"}`}>{mixName(trace, m.id)}</span>
                    {m.id === bestMix && <Badge tone="good">chosen mix</Badge>}
                  </div>
                  <AllocationBar weights={m.weights} order={order} height={10} showLabels />
                  {d && (
                    <div className="num mt-auto flex justify-between pt-2 text-xs text-ink-400">
                      <span>
                        volatility <span className="text-ink-200">{pct(d.vol, 1)}</span>
                      </span>
                      <span>
                        return net <span className="text-ink-200">{pct(d.er, 2)}</span>
                      </span>
                    </div>
                  )}
                </motion.button>
              );
            })}
          </div>
        </Card>
      )}

      {tab === "robustness" && (
        <>
          <Step3Card trace={trace} />
          <ScenarioCard trace={trace} />
        </>
      )}

      {tab === "location" && <LocationCard trace={trace} defaultMixId={bestMix} />}

      {tab === "choices" && <RetirementChoices trace={trace} nMixes={nMixes} lever={lever} />}
    </PageFrame>
  );
}

function PolicyApplied({ trace }: { trace: Trace }) {
  const pol = trace.optimizer.frontier?.policy;
  const isGrid = trace.optimizer.method !== "frontier";
  if (!pol) {
    return isGrid ? (
      <Card>
        <CardTitle icon={<Landmark size={16} />} title="House investment policy" hint="The grid method does not use the house policy; it is kept only for comparison." />
      </Card>
    ) : null;
  }
  const warn = !pol.active || !!pol.relaxed;
  return (
    <Card>
      <CardTitle
        icon={<Landmark size={16} />}
        title="House investment policy"
        hint="The rules the efficient frontier had to respect when building these mixes."
        right={<Badge tone={pol.relaxed ? "bad" : pol.active ? "good" : "warn"}>{pol.relaxed ? "relaxed" : pol.active ? "applied" : "off"}</Badge>}
      />
      {warn && (
        <div className="mb-3 flex items-start gap-2 rounded-xl border border-ci/25 bg-ci/[0.06] px-3.5 py-2.5 text-xs leading-relaxed text-ci">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          <span>
            {pol.relaxed
              ? `The policy could not be met and was dropped for this run: ${pol.relaxed}`
              : "The house policy was switched off for this run. The mixes are pure Markowitz with only the client's risk limits, so they may be concentrated."}
          </span>
        </div>
      )}
      {pol.applied.length > 0 && (
        <ul className="grid gap-x-6 gap-y-1.5 text-xs leading-relaxed text-ink-200 @xl:grid-cols-2">
          {pol.applied.map((r, i) => (
            <li key={i} className="flex gap-2">
              <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-eq" />
              {r}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
