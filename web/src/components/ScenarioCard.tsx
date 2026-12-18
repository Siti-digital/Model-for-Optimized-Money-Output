import { Dices } from "lucide-react";
import { useState } from "react";
import { pct, usdCompact } from "../lib/format";
import type { Trace } from "../lib/types";
import { C } from "../lib/colors";
import { Badge, Card, CardTitle } from "./ui";

interface Beats {
  probability: number;
  ci95: [number, number];
  median_gain: number;
  base_probability?: number;
}
interface PlanBands {
  label: string;
  success_probability: number;
  bands: Record<"p10" | "p25" | "p50" | "p75" | "p90", number>;
}
interface AnchorRow {
  class: string;
  label: string;
  anchor: number;
  s: number;
  n_firms: number;
  firms: string[];
  jpm: number;
  rule: string;
  floor_applied: boolean;
  fallback: boolean;
}
export interface ScenarioBlock {
  mode: string;
  seed?: number;
  n_paths?: number;
  planning_age?: number;
  plans?: Record<string, PlanBands>;
  verdict?: {
    recommended_beats_ci: Beats | null;
    runner_up_beats_ci: Beats | null;
    recommended_beats_runner_up: Beats | null;
    ci_beats_runner_up: Beats | null;
  };
  anchors?: AnchorRow[];
  fallback_classes?: string[];
  method?: { floor: number; fallback_s: number; min_firms: number; inflation: number; firms: string[]; std: string };
  conversions?: { class: string; firm: string; original: number; type: string; converted: number; formula: string }[];
}

const ROLE: Record<string, string> = { recommended: "Recommended plan", ci: "Keep current portfolio (CI)", runner_up: "Runner-up plan" };
const ROLE_COLOR: Record<string, string> = new Proxy({} as Record<string, string>, { get: (_t, k: string) => (k === "recommended" ? C.best : k === "ci" ? C.ci : C.eq) });

/** Shown only when the run used the stochastic CMA scenario (trace.scenario). */
export function ScenarioCard({ trace }: { trace: Trace }) {
  const sc = (trace as unknown as { scenario?: ScenarioBlock }).scenario;
  const [all, setAll] = useState(false);
  const [conv, setConv] = useState(false);
  if (!sc || sc.mode !== "stochastic_cma" || !sc.verdict || !sc.plans || !sc.anchors) return null;
  const v = sc.verdict;
  const main = v.recommended_beats_ci ?? v.ci_beats_runner_up;
  const keepCurrent = !v.recommended_beats_ci;
  const age = sc.planning_age!;
  const roles = Object.keys(sc.plans);
  const maxW = Math.max(...roles.map((r) => sc.plans![r].bands.p90));
  const x = (w: number) => `${Math.max(0, (w / maxW) * 100)}%`;
  const rows = [...sc.anchors].sort((a, b) => b.n_firms - a.n_firms || b.s - a.s);
  const shown = all ? rows : rows.slice(0, 14);

  return (
    <Card>
      <CardTitle
        icon={<Dices size={16} />}
        title="Stochastic CMA: does the verdict survive uncertain market assumptions?"
        hint={`Every simulated future first draws its own expected returns (anchor = median across firms, uncertainty = spread across firms), then draws yearly returns around them. ${sc.n_paths?.toLocaleString()} futures, seed ${sc.seed}.`}
      />
      <div className="grid gap-4 @2xl:grid-cols-[minmax(0,320px)_minmax(0,1fr)]">
        <div className="rounded-xl border border-best/25 bg-best/[0.06] p-4">
          <div className="label">Verdict probability</div>
          <div className="num mt-1 text-5xl font-semibold text-best">{main ? pct(main.probability, 0) : "n/a"}</div>
          <p className="mt-2 text-xs leading-relaxed text-ink-200">
            {keepCurrent
              ? `of simulated futures in which keeping the current portfolio ends with more after-tax wealth at age ${age} than the runner-up plan.`
              : `of simulated futures in which the recommended plan ends with more after-tax wealth at age ${age} than keeping the current portfolio.`}
          </p>
          {main && (
            <p className="num mt-2 text-[11px] text-ink-400">
              95% interval {pct(main.ci95[0], 1)} to {pct(main.ci95[1], 1)} · median gain {usdCompact(main.median_gain)}
              {main.base_probability != null && <> · with fixed J.P. Morgan assumptions: {pct(main.base_probability, 0)}</>}
            </p>
          )}
          <div className="mt-3 space-y-1 border-t border-line/[0.08] pt-3 text-xs text-ink-200">
            {v.runner_up_beats_ci && (
              <div className="flex justify-between gap-2">
                <span>Runner-up beats current</span>
                <span className="num font-semibold">{pct(v.runner_up_beats_ci.probability, 0)}</span>
              </div>
            )}
            {v.recommended_beats_runner_up && (
              <div className="flex justify-between gap-2">
                <span>Recommended beats runner-up</span>
                <span className="num font-semibold">{pct(v.recommended_beats_runner_up.probability, 0)}</span>
              </div>
            )}
          </div>
        </div>

        <div>
          <div className="label mb-2">After-tax wealth at age {age} (today's dollars): 10th to 90th percentile, box 25th to 75th, tick = median</div>
          <div className="space-y-3">
            {roles.map((r) => {
              const b = sc.plans![r].bands;
              return (
                <div key={r}>
                  <div className="mb-1 flex items-baseline justify-between gap-2 text-[11px]">
                    <span className="text-ink-100">
                      <span className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: ROLE_COLOR[r] }} />
                      {ROLE[r] ?? r}
                    </span>
                    <span className="num text-ink-400">
                      p10 {usdCompact(b.p10)} · p50 {usdCompact(b.p50)} · p90 {usdCompact(b.p90)}
                    </span>
                  </div>
                  <div className="relative h-5 rounded bg-line/[0.04]">
                    <div className="absolute top-1/2 h-px -translate-y-1/2" style={{ left: x(b.p10), width: `calc(${x(b.p90)} - ${x(b.p10)})`, background: ROLE_COLOR[r] }} />
                    <div className="absolute top-1 h-3 rounded-sm opacity-60" style={{ left: x(b.p25), width: `calc(${x(b.p75)} - ${x(b.p25)})`, background: ROLE_COLOR[r] }} />
                    <div className="absolute top-0 h-5 w-0.5 bg-ink-100" style={{ left: x(b.p50) }} />
                  </div>
                </div>
              );
            })}
          </div>
          <table className="num mt-3 w-full text-[11px]">
            <thead>
              <tr className="text-left text-ink-500">
                <th className="py-1 font-medium">Plan</th>
                {["p10", "p25", "p50", "p75", "p90"].map((k) => (
                  <th key={k} className="py-1 text-right font-medium">
                    {k}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {roles.map((r) => (
                <tr key={r} className="border-t border-line/[0.05] text-ink-200">
                  <td className="py-1">{ROLE[r] ?? r}</td>
                  {(["p10", "p25", "p50", "p75", "p90"] as const).map((k) => (
                    <td key={k} className="py-1 text-right">
                      {usdCompact(sc.plans![r].bands[k])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="mt-5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <div className="label">Expected return per asset class: anchor ± uncertainty (arithmetic, USD nominal)</div>
          <div className="flex gap-2 text-[11px]">
            <button onClick={() => setAll(!all)} className="text-eq hover:underline">
              {all ? "Show fewer" : `Show all ${rows.length} classes`}
            </button>
            <button onClick={() => setConv(!conv)} className="text-eq hover:underline">
              {conv ? "Hide conversions" : `Conversions (${sc.conversions?.length ?? 0})`}
            </button>
          </div>
        </div>
        <div className="max-h-[360px] overflow-auto rounded-xl border border-line/[0.06]">
          <table className="num w-full text-[11px]">
            <thead className="sticky top-0 bg-ink-850 text-left text-ink-400">
              <tr>
                <th className="px-3 py-2 font-medium">Asset class</th>
                <th className="px-2 py-2 text-right font-medium">Firms</th>
                <th className="px-2 py-2 text-right font-medium">Anchor ± s</th>
                <th className="px-2 py-2 text-right font-medium">J.P. Morgan</th>
                <th className="px-3 py-2 font-medium">Firms used</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((a) => (
                <tr key={a.class} className="border-t border-line/[0.04] text-ink-200">
                  <td className="px-3 py-1.5 font-sans">{a.label}</td>
                  <td className="px-2 py-1.5 text-right">{a.n_firms}</td>
                  <td className="px-2 py-1.5 text-right">
                    {pct(a.anchor, 2)} ± {pct(a.s, 2)}
                    {a.floor_applied && <span title="floor 0.5% applied"> *</span>}
                    {a.fallback && <span title="fewer than 3 firms: fallback uncertainty"> †</span>}
                  </td>
                  <td className="px-2 py-1.5 text-right text-ink-400">{pct(a.jpm, 2)}</td>
                  <td className="px-3 py-1.5 font-sans text-ink-400">{a.firms.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-[11px] leading-relaxed text-ink-500">
          * floor of {pct(sc.method?.floor ?? 0.005, 1)} applied. † fewer than {sc.method?.min_firms} firms ({sc.fallback_classes?.length} classes): uncertainty = the median across classes with {sc.method?.min_firms}+ firms ({pct(sc.method?.fallback_s ?? 0, 2)}).
          Compound-only forecasts are converted with compound + σ²/2; real forecasts (AQR, GMO) first add J.P. Morgan's {pct(sc.method?.inflation ?? 0.024, 1)} inflation.
          Volatility, correlations, fees and taxes are unchanged.
        </p>
        {conv && (
          <div className="mt-2 max-h-[260px] overflow-auto rounded-xl border border-line/[0.06]">
            <table className="num w-full text-[11px]">
              <thead className="sticky top-0 bg-ink-850 text-left text-ink-400">
                <tr>
                  <th className="px-3 py-1.5 font-medium">Class</th>
                  <th className="px-2 py-1.5 font-medium">Firm</th>
                  <th className="px-2 py-1.5 text-right font-medium">Original</th>
                  <th className="px-2 py-1.5 font-medium">Type</th>
                  <th className="px-2 py-1.5 text-right font-medium">Converted</th>
                  <th className="px-3 py-1.5 font-medium">Formula</th>
                </tr>
              </thead>
              <tbody>
                {sc.conversions!.map((c, i) => (
                  <tr key={i} className="border-t border-line/[0.04] text-ink-300">
                    <td className="px-3 py-1">{c.class}</td>
                    <td className="px-2 py-1 font-sans">{c.firm}</td>
                    <td className="px-2 py-1 text-right">{pct(c.original, 2)}</td>
                    <td className="px-2 py-1 font-sans">{c.type}</td>
                    <td className="px-2 py-1 text-right">{pct(c.converted, 2)}</td>
                    <td className="px-3 py-1 text-ink-500">{c.formula}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="mt-2 flex flex-wrap gap-1.5">
          {sc.method?.firms.map((f) => (
            <Badge key={f} tone="muted">
              {f.split(" (")[0]}
            </Badge>
          ))}
        </div>
      </div>
    </Card>
  );
}
